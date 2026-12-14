"""Pure native-profile correspondence over owner-selected bytes, never enrollment."""

from __future__ import annotations

from dataclasses import dataclass

from fastapi import HTTPException

from ai_support.configuration_native_resources import (
    MAX_BYTES,
    _check_native_resource_reviews,
    _NativeProfileRevision,
    _revision_declaration,
    _scalars,
    _validate,
)
from ai_support.configuration_references import _index, _registry_correspondence
from ai_support.contracts import canonical_json
from ai_support.credential_connections import review_binding as connection_review
from ai_support.deployment_control.configuration_evidence_migration import INPUT_LIMITS
from ai_support.integration_identities.service import validate_intent

from . import change_storage as storage

METADATA_BYTES = 16 * 1024
_ERROR = "native_profile_review_binding"
_RESULT_FIELDS = {
    "version",
    "kind",
    "scope",
    "connection_id",
    "generation",
    "authorization_generation",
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
    "integration_profile_id",
    "native_profile_revision",
    "native_configuration_digest",
    "target",
    "authentication_profile_id",
    "destination_binding_id",
    "reviewed_connection_id",
    "reserved_identity_binding",
    "qualified_for_runtime",
}


class NativeProfileReviewBindingError(ValueError):
    """Fixed diagnostic without configuration, identity, reservation or SQL contents."""


def _require(value):
    if not value:
        raise NativeProfileReviewBindingError(_ERROR)


def _native_profile_review_command(raw_enrollment, raw_native_profile_create, *, schema):
    """Validate the two complete commands without admission or authentication."""
    try:
        enrollment = connection_review._connection_review_command(raw_enrollment, schema=schema)
        configuration = connection_review._document(
            raw_native_profile_create, "NativeIntegrationProfileCreate", schema
        )
        _scalars(configuration)
        return enrollment, configuration
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError, RecursionError):
        raise NativeProfileReviewBindingError(_ERROR) from None


@dataclass(frozen=True, slots=True, repr=False)
class _CurrentNativeProfileReviewObservation:
    metadata_bytes: bytes

    def __post_init__(self):
        try:
            value = storage._json(self.metadata_bytes, METADATA_BYTES)
            _require(type(value) is dict and set(value) == _RESULT_FIELDS)
            _require(type(value["version"]) is int and value["version"] == 1)
            _require(value["kind"] == "current_native_profile_review_correspondence")
            _require(value["qualified_for_runtime"] is False)
        except (ValueError, TypeError, KeyError, RecursionError):
            raise NativeProfileReviewBindingError(_ERROR) from None

    @property
    def document(self):
        return storage._json(self.metadata_bytes, METADATA_BYTES)

    @property
    def qualified_for_runtime(self):
        return False

    def __repr__(self):
        return "<CurrentNativeProfileReviewObservation redacted>"

    def __reduce__(self):
        raise TypeError("Private native profile review observations cannot be serialized")

    def __reduce_ex__(self, protocol):
        return self.__reduce__()

    def __getstate__(self):
        return self.__reduce__()


def _reserved_identity(request, pins, raw_record, scope, schema):
    """Check reservation integrity only; native declarations have no identity approval."""
    _require(type(pins) is tuple and len(pins) == 3)
    if request["auth_profile"] == "none":
        _require(request["identity_id"] is None and raw_record is None)
        _require(all(value is None for value in pins))
        return None
    identity = connection_review._document(raw_record, "IntegrationIdentity", schema)
    # The identity owner accepts RFC 3339 offsets and arbitrary fractional
    # precision within the record bound, independently of review timestamps.
    _scalars({name: value for name, value in identity.items() if name != "review_due_at"})
    expected = {"identity_id": pins[0], "generation": pins[1], "intent_digest": pins[2]}
    _validate("IntegrationIdentityBinding", expected, schema)
    storage._integer(pins[1])
    connection_review._same(expected, {name: identity[name] for name in expected})
    connection_review._same(request["identity_id"], identity["identity_id"])
    for name in ("tenant_id", "application_project_id", "environment_id"):
        connection_review._same(identity[name], scope[name])
    _require(
        identity["owner_scope"] == "project" and identity["verification_state"] == "unverified"
    )
    connection_review._same(identity["generation"], 1)
    intent = {
        name: identity[name] for name in schema["$defs"]["IntegrationIdentityRequest"]["properties"]
    }
    _validate("IntegrationIdentityRequest", intent, schema)
    try:
        validate_intent(intent)
    except HTTPException:
        raise NativeProfileReviewBindingError(_ERROR) from None
    connection_review._same(
        identity["intent_digest"], connection_review._sha(canonical_json(intent))
    )
    return expected


def _native_declaration(profile, current, configuration, profile_id, scope, schema):
    _require(type(current) is _NativeProfileRevision)
    declarations = _check_native_resource_reviews(
        profile, schema=schema, expected_environment_id=scope["environment_id"]
    )
    selected = [
        row
        for row in declarations
        if row.resource_kind == "native_integration_profile"
        and row.resource_id == profile_id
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
    connection_review._same(profile_id, current.profile_id, binding["resource_id"])
    # The shared revision reader checks the entire immutable draft projection.
    # Its Python equality is supplemented with strict record integer schemas.
    connection_review._document(current.record_bytes, "NativeIntegrationProfile", schema)
    observed = _revision_declaration(binding, current, schema)
    connection_review._same(observed, declaration)
    connection_review._same(configuration, declaration["configuration"])
    return binding


def _compare_current_native_profile_review(
    *,
    raw_enrollment,
    raw_native_profile_create,
    integration_profile_id,
    connection_id,
    current_native_revision,
    raw_reservation_request,
    reservation_request_sha256,
    raw_reservation_record,
    identity_pins,
    raw_identity_record,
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
    """Compare selected originals without granting current-read or runtime authority."""
    try:
        _require(type(scope) is dict)
        scope = storage._scope(scope)
        integration_profile_id = storage._text(integration_profile_id)
        head_revision = storage._integer(head_revision)
        import_receipt_sha256 = storage._hex(import_receipt_sha256)
        command, configuration = _native_profile_review_command(
            raw_enrollment, raw_native_profile_create, schema=schema
        )
        request, record = connection_review._reservation(
            raw_reservation_request,
            raw_reservation_record,
            reservation_request_sha256,
            connection_id,
            scope,
            command,
            schema,
        )
        connection_review._same(integration_profile_id, request["integration_profile_id"])
        revision = connection_review._document(
            raw_revision, "DesiredConfigurationRevision", schema, limit=INPUT_LIMITS["raw_revision"]
        )
        storage._integer(revision["generation"])
        manifest = connection_review._document(raw_manifest, "ReleaseManifest", schema)
        _require(type(raw_payload) is bytes and 0 < len(raw_payload) <= MAX_BYTES)
        release_digest = storage._hex(release_manifest_digest)
        connection_review._same(connection_review._sha(raw_manifest), release_digest)
        metadata, blobs, profile = connection_review._project_review(
            retained, scope, command, revision, raw_payload, release_digest, schema
        )
        for name, raw in (
            ("raw_revision", raw_revision),
            ("raw_payload", raw_payload),
            ("raw_manifest", raw_manifest),
        ):
            _require(type(raw) is bytes and raw == blobs[name])
        registry, _, _, _ = _registry_correspondence(
            profile=profile, manifest=manifest, raw_registry=raw_registry, schema=schema
        )
        binding = _native_declaration(
            profile, current_native_revision, configuration, integration_profile_id, scope, schema
        )
        reviewed_connection = configuration["connection_id"]
        if reviewed_connection is not None:
            connection_review._same(reviewed_connection, connection_id)
        services = _index(profile["spec"]["services"], "binding_id")
        authentication = _index(registry["authentication_profiles"], "profile_id")
        auth = authentication[request["authentication_profile_id"]]
        _scalars(auth)
        connection_review._same(configuration["authentication_profile_id"], auth["profile_id"])
        connection_review._same(configuration["target"], request["target"], auth["target"])
        connection_review._same(request["auth_profile"], auth["auth_profile"])
        endpoint = configuration["endpoint_policy"]
        destination = endpoint["destination_binding_id"]
        connection_review._same(destination, request["destination_binding_id"])
        _require(destination in services and destination in auth["allowed_destination_binding_ids"])
        if configuration["transport"] == "ssh" or request["auth_profile"] == "ssh_key":
            _require(
                configuration["target"]["kind"] == "git"
                and configuration["transport"] == "ssh"
                and request["auth_profile"] == "ssh_key"
                and auth["credential_scheme"] == "ssh_private_key"
                and bool(endpoint["ssh_host_key_fingerprints"])
            )
        if request["auth_profile"] == "none":
            _require(configuration["transport"] == "https")
        identity = _reserved_identity(request, identity_pins, raw_identity_record, scope, schema)
        evidence = metadata["review_evidence"]
        result = {
            "version": 1,
            "kind": "current_native_profile_review_correspondence",
            "scope": scope,
            "connection_id": connection_id,
            "generation": record["generation"],
            "authorization_generation": record["authorization_generation"],
            "desired_generation": revision["generation"],
            "head_revision": head_revision,
            "import_receipt_sha256": import_receipt_sha256,
            "configuration_digest": revision["configuration_digest"],
            "repository_binding_id": revision["repository_binding_id"],
            "commit_sha": revision["commit_sha"],
            "release_manifest_digest": release_digest,
            "review_evidence_id": evidence["review_evidence_id"],
            "evidence_artifact_id": evidence["evidence_artifact_id"],
            "review_metadata_sha256": connection_review._sha(retained.metadata_bytes),
            "integration_profile_id": integration_profile_id,
            "native_profile_revision": binding["revision"],
            "native_configuration_digest": binding["configuration_digest"],
            "target": configuration["target"],
            "authentication_profile_id": auth["profile_id"],
            "destination_binding_id": destination,
            "reviewed_connection_id": reviewed_connection,
            "reserved_identity_binding": identity,
            "qualified_for_runtime": False,
        }
        return _CurrentNativeProfileReviewObservation(canonical_json(result))
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError, RecursionError):
        raise NativeProfileReviewBindingError(_ERROR) from None
