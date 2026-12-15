"""Pure current artifact correspondence; no admission, provider or publication effects."""

from __future__ import annotations

import re
from dataclasses import dataclass

from ai_support.configuration_native_resources import (
    MAX_BYTES,
    _ArtifactDestinationRevision,
    _check_native_resource_reviews,
    _revision_declaration,
    _scalars,
)
from ai_support.contracts import canonical_json
from ai_support.credential_connections import review_binding as connection_review
from ai_support.native_profiles import change_storage as storage
from ai_support.native_profiles import connection_review_binding as native_review

METADATA_BYTES = 32 * 1024
_ERROR = "artifact_destination_review_binding"
_TARGET_KINDS = {
    "oci_image": "oci_registry",
    "oci_chart": "oci_registry",
    "helm_chart": "helm_repository",
    "release_asset": "provider_api",
}
_CONNECTION_INPUTS = {
    "raw_enrollment",
    "raw_native_profile_create",
    "integration_profile_id",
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
_CONNECTION_FIELDS = {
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
    "destination_id",
    "destination_revision",
    "destination_configuration_digest",
    "artifact_kind",
    "connection",
    "qualified_for_runtime",
}
_COMMIT = re.compile(r"(?:[a-f0-9]{40}|[a-f0-9]{64})\Z")


class ArtifactDestinationReviewBindingError(ValueError):
    """Fixed diagnostic without destination, reservation, identity or review contents."""


def _require(value):
    if not value:
        raise ArtifactDestinationReviewBindingError(_ERROR)


def _artifact_destination_review_commands(
    raw_artifact_destination_create,
    raw_native_profile_create,
    raw_connection_enrollment,
    *,
    schema,
):
    """Validate complete canonical commands before any owner lock or admission read."""
    try:
        enrollment, native = native_review._native_profile_review_command(
            raw_connection_enrollment, raw_native_profile_create, schema=schema
        )
        configuration = connection_review._document(
            raw_artifact_destination_create, "ArtifactDestinationCreate", schema
        )
        _scalars(configuration)
        _require(native["target"]["kind"] == _TARGET_KINDS[configuration["artifact_kind"]])
        return configuration, enrollment
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError, RecursionError):
        raise ArtifactDestinationReviewBindingError(_ERROR) from None


def _validate_result(value):
    _require(type(value) is dict and set(value) == _RESULT_FIELDS)
    _require(type(value["version"]) is int and value["version"] == 1)
    _require(value["kind"] == "current_artifact_destination_review_correspondence")
    _require(value["qualified_for_runtime"] is False)
    _require(type(value["scope"]) is dict)
    storage._scope(value["scope"])
    for name in (
        "destination_id",
        "repository_binding_id",
        "review_evidence_id",
        "evidence_artifact_id",
    ):
        storage._text(value[name])
    for name in ("destination_revision", "desired_generation", "head_revision"):
        storage._integer(value[name])
    for name in (
        "destination_configuration_digest",
        "import_receipt_sha256",
        "configuration_digest",
        "release_manifest_digest",
        "review_metadata_sha256",
    ):
        storage._hex(value[name])
    _require(type(value["commit_sha"]) is str and _COMMIT.fullmatch(value["commit_sha"]))
    _require(type(value["artifact_kind"]) is str and value["artifact_kind"] in _TARGET_KINDS)
    connection = value["connection"]
    _require(type(connection) is dict and set(connection) == _CONNECTION_FIELDS)
    for name in (
        "connection_id",
        "integration_profile_id",
        "authentication_profile_id",
        "destination_binding_id",
    ):
        storage._text(connection[name])
    for name in ("generation", "authorization_generation", "native_profile_revision"):
        storage._integer(connection[name])
    storage._hex(connection["native_configuration_digest"])
    target = connection["target"]
    _require(type(target) is dict and set(target) == {"kind", "definition_id"})
    _require(target["kind"] == _TARGET_KINDS[value["artifact_kind"]])
    storage._text(target["definition_id"])
    reviewed = connection["reviewed_connection_id"]
    if reviewed is not None:
        storage._text(reviewed)
        connection_review._same(reviewed, connection["connection_id"])
    identity = connection["reserved_identity_binding"]
    if identity is not None:
        _require(
            type(identity) is dict
            and set(identity) == {"identity_id", "generation", "intent_digest"}
        )
        storage._text(identity["identity_id"])
        storage._integer(identity["generation"])
        storage._hex(identity["intent_digest"])


@dataclass(frozen=True, slots=True, repr=False)
class _CurrentArtifactDestinationReviewObservation:
    metadata_bytes: bytes

    def __post_init__(self):
        try:
            _validate_result(storage._json(self.metadata_bytes, METADATA_BYTES))
        except (ValueError, TypeError, KeyError, AttributeError, OverflowError, RecursionError):
            raise ArtifactDestinationReviewBindingError(_ERROR) from None

    @property
    def document(self):
        return storage._json(self.metadata_bytes, METADATA_BYTES)

    @property
    def qualified_for_runtime(self):
        return False

    def __repr__(self):
        return "<CurrentArtifactDestinationReviewObservation redacted>"

    def __reduce__(self):
        raise TypeError("Private artifact destination review observations cannot be serialized")

    def __reduce_ex__(self, protocol):
        return self.__reduce__()

    def __getstate__(self):
        return self.__reduce__()


def _artifact_declaration(profile, current, configuration, destination_id, scope, schema):
    _require(type(current) is _ArtifactDestinationRevision)
    declarations = _check_native_resource_reviews(
        profile, schema=schema, expected_environment_id=scope["environment_id"]
    )
    selected = [
        row
        for row in declarations
        if row.resource_kind == "artifact_destination"
        and row.resource_id == destination_id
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
    connection_review._same(destination_id, current.destination_id, binding["resource_id"])
    # Supplement the shared projection's equality with strict schema integers.
    connection_review._document(current.record_bytes, "ArtifactDestination", schema)
    observed = _revision_declaration(binding, current, schema)
    connection_review._same(observed, declaration)
    connection_review._same(configuration, declaration["configuration"])
    return binding


def _compare_current_artifact_destination_review(
    *,
    destination_id,
    current_artifact_destination_revision,
    raw_artifact_destination_create,
    connection,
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
    """Compare current originals once; the result supplies no continuing authority."""
    try:
        _require(type(connection) is dict and set(connection) == _CONNECTION_INPUTS)
        _require(type(scope) is dict)
        scope = storage._scope(scope)
        destination_id = storage._text(destination_id)
        configuration, _ = _artifact_destination_review_commands(
            raw_artifact_destination_create,
            connection["raw_native_profile_create"],
            connection["raw_enrollment"],
            schema=schema,
        )
        connection_review._same(configuration["connection_id"], connection["connection_id"])
        native = native_review._compare_current_native_profile_review(
            **connection,
            raw_revision=raw_revision,
            raw_payload=raw_payload,
            raw_manifest=raw_manifest,
            raw_registry=raw_registry,
            release_manifest_digest=release_manifest_digest,
            retained=retained,
            scope=scope,
            head_revision=head_revision,
            import_receipt_sha256=import_receipt_sha256,
            schema=schema,
        )
        _require(type(native) is native_review._CurrentNativeProfileReviewObservation)
        # The native comparator has authenticated this same bounded payload against
        # retained originals. Select the artifact declaration from those bytes.
        binding = _artifact_declaration(
            storage._json(raw_payload, MAX_BYTES),
            current_artifact_destination_revision,
            configuration,
            destination_id,
            scope,
            schema,
        )
        document = native.document
        result = {
            **{name: document[name] for name in _COMMON_FIELDS},
            "version": 1,
            "kind": "current_artifact_destination_review_correspondence",
            "destination_id": destination_id,
            "destination_revision": binding["revision"],
            "destination_configuration_digest": binding["configuration_digest"],
            "artifact_kind": configuration["artifact_kind"],
            "connection": {name: document[name] for name in _CONNECTION_FIELDS},
            "qualified_for_runtime": False,
        }
        return _CurrentArtifactDestinationReviewObservation(canonical_json(result))
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError, RecursionError):
        raise ArtifactDestinationReviewBindingError(_ERROR) from None
