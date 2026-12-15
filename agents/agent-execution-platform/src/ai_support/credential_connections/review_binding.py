"""Current connection correspondence over owner-selected bytes; never enrollment authority."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

from fastapi import HTTPException

from ai_support import configuration_review as review
from ai_support._protected_key import check_cancelled
from ai_support.configuration_native_resources import MAX_BYTES, _scalars, _validate
from ai_support.configuration_protocol_references import _check_native_protocol_one
from ai_support.configuration_references import _index, _registry_correspondence
from ai_support.contracts import canonical_json
from ai_support.credential_connections.configuration_validation import (
    _validate_connection_text,
    _validate_smtp_configuration,
)
from ai_support.deployment_control.configuration_evidence_migration import INPUT_LIMITS
from ai_support.integration_identities.service import validate_intent
from ai_support.native_profiles import change_review_binding as retained_review
from ai_support.native_profiles import change_storage as storage
from ai_support.native_profiles.change_migration import SCOPE

COMMAND_BYTES = 16 * 1024
METADATA_BYTES = 16 * 1024
_ERROR = "connection_review_binding"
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
    "mcp_server_id",
    "authentication_profile_id",
    "destination_binding_id",
    "identity_binding",
    "qualified_for_runtime",
}
_NATIVE_RESULT_FIELDS = (_RESULT_FIELDS - {"mcp_server_id"}) | {
    "protocol_definition_sha256",
    "protocol_correspondence_sha256",
    "native_connection_request_sha256",
    "target",
    "smtp_profile_binding",
}


class ConnectionReviewBindingError(ValueError):
    """Fixed diagnostic without reservation, identity, configuration or SQL contents."""


def _require(value):
    if not value:
        raise ConnectionReviewBindingError(_ERROR)


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _same(*values):
    encoded = [canonical_json(value) for value in values]
    _require(all(value == encoded[0] for value in encoded[1:]))


def _document(raw, name, schema, *, limit=MAX_BYTES):
    value = storage._json(raw, limit)
    _validate(name, value, schema)
    return value


def _connection_review_command(raw, *, schema):
    """Check only the closed command; this does not admit the caller or its pins."""
    try:
        value = _document(raw, "ConnectionEnrollment", schema, limit=COMMAND_BYTES)
        _scalars(value)
        for name in (
            "expected_generation",
            "expected_authorization_generation",
            "expected_desired_generation",
        ):
            storage._integer(value[name])
        return value
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError, RecursionError):
        raise ConnectionReviewBindingError(_ERROR) from None


@dataclass(frozen=True, slots=True, repr=False)
class _CurrentConnectionReviewObservation:
    metadata_bytes: bytes

    def __post_init__(self):
        try:
            value = storage._json(self.metadata_bytes, METADATA_BYTES)
            _require(type(value) is dict)
            kind = value["kind"]
            if kind == "current_mcp_connection_review_correspondence":
                _require(set(value) == _RESULT_FIELDS)
            else:
                _require(kind == "current_native_connection_review_correspondence")
                _require(set(value) == _NATIVE_RESULT_FIELDS)
                for field in (
                    "protocol_definition_sha256",
                    "protocol_correspondence_sha256",
                    "native_connection_request_sha256",
                ):
                    storage._hex(value[field])
                target = value["target"]
                _require(type(target) is dict and set(target) == {"kind", "definition_id"})
                _require(target["kind"] in {"provider_api", "smtp"})
                storage._text(target["definition_id"])
                smtp = value["smtp_profile_binding"]
                if target["kind"] == "provider_api":
                    _require(smtp is None)
                else:
                    _require(
                        type(smtp) is dict
                        and set(smtp) == {"profile_id", "revision", "profile_sha256"}
                    )
                    storage._text(smtp["profile_id"])
                    _require(storage._integer(smtp["revision"]) <= 2147483647)
                    storage._hex(smtp["profile_sha256"])
            _require(type(value["version"]) is int and value["version"] == 1)
            _require(value["qualified_for_runtime"] is False)
        except (ValueError, TypeError, KeyError, RecursionError):
            raise ConnectionReviewBindingError(_ERROR) from None

    @property
    def document(self):
        return storage._json(self.metadata_bytes, METADATA_BYTES)

    @property
    def qualified_for_runtime(self):
        return False

    def __repr__(self):
        return "<CurrentConnectionReviewObservation redacted>"

    def __reduce__(self):
        raise TypeError("Private connection review observations cannot be serialized")

    def __reduce_ex__(self, protocol):
        return self.__reduce__()

    def __getstate__(self):
        return self.__reduce__()


def _reservation(raw_request, raw_record, request_digest, connection_id, scope, command, schema):
    request = _document(raw_request, "ConnectionCreate", schema)
    record = _document(raw_record, "CredentialConnection", schema)
    _validate_connection_text(request)
    _validate_smtp_configuration(request)
    _same(_sha(raw_request), storage._hex(request_digest))
    _same(request["application_project_id"], scope["application_project_id"])
    _same(request["environment_id"], scope["environment_id"])
    expected = {
        **request,
        "connection_id": storage._text(connection_id),
        "tenant_id": scope["tenant_id"],
        "owner_scope": "project",
        "approved_configuration_digest": None,
        "generation": 1,
        "authorization_generation": 1,
        "credential_generation": None,
        "credential_ref": None,
        "state": "reserved",
        "granted_scopes": [],
        "verified_subject": None,
        "verified_provider_tenant": None,
        "expires_at": None,
        "last_verified_at": None,
        "refresh_supported": False,
        "upstream_revocation": "not_requested",
        "blocking_codes": ["configuration_review_required"],
        "workload_identity_binding_id": None,
    }
    _same(record, expected)
    _same(command["expected_generation"], record["generation"])
    _same(command["expected_authorization_generation"], record["authorization_generation"])
    return request, record


def _project_review(retained, scope, command, revision, raw_payload, release_digest, schema):
    metadata, blobs, profile = retained_review._retained_documents(retained, schema)
    _same(scope, {name: metadata[name] for name in SCOPE})
    _same(profile["metadata"]["name"], scope["deployment_id"])
    semantic, evidence, verification = (
        metadata[name] for name in ("semantic_request", "review_evidence", "verification")
    )
    policy = review._policy(blobs["raw_policy"])
    _require(policy["provider"] == "github")
    intent = retained_review._review_intent(blobs["review_intent"], policy=policy, scope=scope)
    _same(command["expected_desired_generation"], revision["generation"])
    _same(
        command["configuration_review_evidence_id"],
        revision["review_evidence_id"],
        evidence["review_evidence_id"],
    )
    _same(
        command["expected_reviewed_configuration_digest"],
        revision["configuration_digest"],
        evidence["configuration_digest"],
        intent["configuration_digest"],
        _sha(raw_payload),
    )
    _same(
        revision["repository_binding_id"],
        evidence["repository_binding_id"],
        intent["repository_binding_id"],
        semantic["repository_binding_id"],
    )
    _same(scope["environment_id"], revision["environment_id"], intent["environment_id"])
    _same(revision["commit_sha"], evidence["commit_sha"], verification["merge_commit_sha"])
    _same(
        release_digest, intent["release_manifest_digest"], verification["release_manifest_sha256"]
    )
    _same(intent["review_scope"], evidence["review_scope"])
    _same(intent["review_policy_digest"], evidence["review_policy_digest"])
    _same(_sha(blobs["review_intent"]), evidence["candidate_digest"])
    _same(intent["review_head_commit_sha"], verification["review_head_commit_sha"])
    for name in ("review_request_id", "application_directory"):
        _same(intent[name], semantic[name])
    repository = _document(
        blobs["raw_repository_binding"],
        "ConfigurationRepositoryBinding",
        schema,
        limit=INPUT_LIMITS["raw_repository_binding"],
    )
    selected = [
        row
        for row in profile["spec"]["configuration_repositories"]
        if row["binding_id"] == revision["repository_binding_id"]
    ]
    _require(len(selected) == 1)
    for name, field in (
        ("repository_binding_id", "binding_id"),
        ("environment_id", "environment_id"),
        ("provider", "provider"),
        ("service_binding_id", "service_binding_id"),
        ("repository_id", "repository_id"),
        ("target_branch", "target_branch"),
    ):
        _same(intent[name], repository[field], selected[0][field])
    directory = intent["application_directory"]
    _require(all(part not in {"", ".", ".."} for part in directory.split("/")))
    _require(directory in repository["allowed_config_paths"])
    _require(directory in selected[0]["allowed_config_paths"])
    retained_review._verification(
        blobs,
        verification,
        intent,
        evidence,
        profile,
        release_digest,
        prior_commit_sha=semantic["prior_desired_commit_sha"],
    )
    return metadata, blobs, profile


def _identity(request, integration, pins, raw_record, scope, schema):
    _require(type(pins) is tuple and len(pins) == 3)
    binding = integration["identity_binding"]
    if request["auth_profile"] == "none":
        _require(binding is None and request["identity_id"] is None and raw_record is None)
        _require(all(value is None for value in pins))
        return None
    _require(binding is not None)
    identity = _document(raw_record, "IntegrationIdentity", schema)
    # Identity intent permits RFC 3339 offsets, lowercase t/z and arbitrary
    # fractional precision within the bounded record, unlike review timestamps.
    _scalars({name: value for name, value in identity.items() if name != "review_due_at"})
    expected = {"identity_id": pins[0], "generation": pins[1], "intent_digest": pins[2]}
    _validate("IntegrationIdentityBinding", expected, schema)
    storage._integer(pins[1])
    _same(binding, expected, {name: identity[name] for name in expected})
    _same(request["identity_id"], identity["identity_id"])
    for name in ("tenant_id", "application_project_id", "environment_id"):
        _same(identity[name], scope[name])
    _require(
        identity["owner_scope"] == "project" and identity["verification_state"] == "unverified"
    )
    _same(identity["generation"], 1)
    intent = {
        name: identity[name] for name in schema["$defs"]["IntegrationIdentityRequest"]["properties"]
    }
    _validate("IntegrationIdentityRequest", intent, schema)
    try:
        validate_intent(intent)
    except HTTPException:
        raise ConnectionReviewBindingError(_ERROR) from None
    _same(identity["intent_digest"], _sha(canonical_json(intent)))
    return expected


def _native_result(protocol, integration, connection_id):
    """Project the actual one-profile kernel result, never a second native policy."""
    _require(protocol.scope == "native-protocol-declaration-correspondence")
    _require(protocol.selection == "one_native" and protocol.qualified_for_runtime is False)
    _require(type(protocol.profiles) is tuple and len(protocol.profiles) == 1)
    selected = protocol.profiles[0]
    _same(selected.profile_id, integration["profile_id"])
    _same(selected.connection_id, connection_id)
    _same(selected.transport, integration["transport"])
    _same(selected.protocol_revision, integration["protocol_revision"])
    _same(selected.binding_id, integration["binding_id"])
    _same(selected.authentication_profile_id, integration["authentication_profile_id"])
    _same(selected.connection_request_sha256, integration["native_connection_request_sha256"])
    _require(protocol.unchecked_current_authority_profile_ids == (selected.profile_id,))
    smtp = selected.smtp_profile
    _require((smtp is None) == (selected.transport == "rest"))
    return {
        "kind": "current_native_connection_review_correspondence",
        "protocol_definition_sha256": selected.definition_sha256,
        "protocol_correspondence_sha256": protocol.correspondence_sha256,
        "native_connection_request_sha256": selected.connection_request_sha256,
        "target": {"kind": selected.target_kind, "definition_id": selected.target_definition_id},
        "smtp_profile_binding": None
        if smtp is None
        else {
            "profile_id": smtp.profile_id,
            "revision": smtp.revision,
            "profile_sha256": smtp.profile_sha256,
        },
    }


def _compare_current_connection_review(
    *,
    raw_enrollment,
    connection_id,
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
    cancel_event,
):
    """Compare already selected originals without authenticating or enrolling them."""
    check_cancelled(cancel_event)
    try:
        _require(type(scope) is dict)
        scope = storage._scope(scope)
        head_revision = storage._integer(head_revision)
        import_receipt_sha256 = storage._hex(import_receipt_sha256)
        command = _connection_review_command(raw_enrollment, schema=schema)
        request, record = _reservation(
            raw_reservation_request,
            raw_reservation_record,
            reservation_request_sha256,
            connection_id,
            scope,
            command,
            schema,
        )
        revision = _document(
            raw_revision, "DesiredConfigurationRevision", schema, limit=INPUT_LIMITS["raw_revision"]
        )
        storage._integer(revision["generation"])
        manifest = _document(raw_manifest, "ReleaseManifest", schema)
        _require(type(raw_payload) is bytes and 0 < len(raw_payload) <= MAX_BYTES)
        release_digest = storage._hex(release_manifest_digest)
        _same(_sha(raw_manifest), release_digest)
        metadata, blobs, profile = _project_review(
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
        integrations = _index(profile["spec"]["integration_profiles"], "profile_id")
        services = _index(profile["spec"]["services"], "binding_id")
        authentication = _index(registry["authentication_profiles"], "profile_id")
        servers = _index(registry["mcp_servers"], "server_id")
        integration = integrations[request["integration_profile_id"]]
        _same(integration["connection_id"], connection_id)
        _require(sum(row["connection_id"] == connection_id for row in integrations.values()) == 1)
        _same(integration["binding_id"], request["destination_binding_id"])
        _require(integration["binding_id"] in services)
        _same(integration["authentication_profile_id"], request["authentication_profile_id"])
        auth = authentication[request["authentication_profile_id"]]
        _same(integration["auth_profile"], request["auth_profile"], auth["auth_profile"])
        if integration["transport"] in {"rest", "smtp"}:
            _same(
                integration["native_connection_request_sha256"],
                storage._hex(reservation_request_sha256),
                _sha(raw_reservation_request),
            )
            protocol = _check_native_protocol_one(
                integration_profile_id=integration["profile_id"],
                connection_id=connection_id,
                raw_connection_request=raw_reservation_request,
                raw_payload=raw_payload,
                raw_manifest=raw_manifest,
                raw_registry=raw_registry,
                schema=schema,
                expected_environment_id=scope["environment_id"],
                cancel_event=cancel_event,
            )
            selected = _native_result(protocol, integration, connection_id)
        else:
            _require(integration["transport"] in {"stdio", "streamable_http"})
            server_id = storage._text(integration["mcp_server_id"])
            _same(request["target"], auth["target"], {"kind": "mcp", "definition_id": server_id})
            server = servers[server_id]
            for name in ("transport", "protocol_revision"):
                _same(integration[name], server[name])
            _require(request["auth_profile"] in server["auth_profiles"])
            _require(integration["binding_id"] in auth["allowed_destination_binding_ids"])
            selected = {
                "kind": "current_mcp_connection_review_correspondence",
                "mcp_server_id": server_id,
            }
        identity = _identity(
            request, integration, identity_pins, raw_identity_record, scope, schema
        )
        evidence = metadata["review_evidence"]
        result = {
            "version": 1,
            **selected,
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
            "review_metadata_sha256": _sha(retained.metadata_bytes),
            "integration_profile_id": integration["profile_id"],
            "authentication_profile_id": auth["profile_id"],
            "destination_binding_id": integration["binding_id"],
            "identity_binding": identity,
            "qualified_for_runtime": False,
        }
        observation = _CurrentConnectionReviewObservation(canonical_json(result))
        check_cancelled(cancel_event)
        return observation
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError, RecursionError):
        raise ConnectionReviewBindingError(_ERROR) from None
