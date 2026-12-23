"""Closed fresh-installation data; parsing never grants dispatch or SQL authority."""

from dataclasses import dataclass

from ai_support.contracts import canonical_json, strict_json
from ai_support.db.application_service_binding import validate_binding
from ai_support.deployment_control.installation_database_io import validate_payload, validate_target
from ai_support.deployment_control.installation_domain_profiles import origin_profile
from ai_support.deployment_control.installation_schema_authority import validate_projection
from ai_support.local_operators.journal import ObjectVersion, digest, sha, shape

CONTEXT_BYTES = 64 * 1024
_FIELDS = {
    "format",
    "profile_sha256",
    "deployment_id",
    "environment_id",
    "domain_databases",
    "application_service_database_binding",
    "database_origin",
    "schema",
}


def _validate(value, payload):
    payload = validate_payload(payload)
    if origin_profile(payload["origin"]).domain != "application_db":
        raise ValueError("application_installation_context_domain")
    shape(value, _FIELDS)
    if value["format"] != "aep.application-installation-context.v1":
        raise ValueError("application_installation_context_format")
    origin = payload["origin"]
    duplicated_origin = value["database_origin"]
    if canonical_json(duplicated_origin) != canonical_json(origin):
        raise ValueError("application_installation_context_join")
    # Canonical bytes normalize integral floats; validate the original types too.
    validate_target(duplicated_origin["target"])
    ObjectVersion.parse(
        duplicated_origin["installation"]["genesis_head"],
        origin["installation"]["genesis_head"]["key"],
    )
    validate_projection(value["schema"], origin)
    if (
        sha(value["profile_sha256"]) != origin["profile_sha256"]
        or value["schema"] != payload["schema"]
        or value["deployment_id"] != origin["identity"]["deployment_id"]
        or value["environment_id"] != origin["identity"]["environment_id"]
    ):
        raise ValueError("application_installation_context_join")
    validate_binding(
        value["application_service_database_binding"],
        value["domain_databases"],
        deployment_id=value["deployment_id"],
        environment_id=value["environment_id"],
    )
    if value["domain_databases"]["application"] != payload["binding"]:
        raise ValueError("application_installation_context_binding")
    raw = canonical_json(value)
    if len(raw) > CONTEXT_BYTES:
        raise ValueError("application_installation_context_bounds")
    return raw


@dataclass(frozen=True, slots=True, repr=False)
class _ApplicationInstallationContext:
    """Immutable projection, not a capability; lifecycle owns authenticated borrowing."""

    raw: bytes

    def values(self, payload):
        if type(self.raw) is not bytes:
            raise ValueError("application_installation_context_bytes")
        value = strict_json(self.raw, max_bytes=CONTEXT_BYTES)
        if _validate(value, payload) != self.raw:
            raise ValueError("application_installation_context_canonical")
        return value


def _wire_context(context, payload):
    """Parent transport requires the private data type, never a dictionary grant."""
    if origin_profile(payload["origin"]).domain != "application_db":
        if context is not None:
            raise ValueError("application_installation_context_absent")
        return None
    if type(context) is not _ApplicationInstallationContext:
        raise ValueError("application_installation_context_type")
    return context.values(payload)


def _read_context(value, payload):
    """Validate the fixed FD representation before connection; no issuer is created."""
    if origin_profile(payload["origin"]).domain != "application_db":
        if value is not None:
            raise ValueError("application_installation_context_absent")
        return None
    return _ApplicationInstallationContext(_validate(value, payload))


def _validate_capture(payload, manifest):
    """Join the schema to the already verified captured-package manifest."""
    profile = origin_profile(payload["origin"])
    schema = payload["schema"]
    origin = schema["origin"]
    if (
        manifest["domain"] != profile.domain
        or manifest["format"] != profile.manifest_format
        or manifest["runner"] != profile.runner
        or manifest["target_version"] != profile.target_version
        or manifest["postconditions_version"] != profile.postconditions_version
        or origin["migration_manifest_sha256"] != digest(canonical_json(manifest))
        or origin["package_files_sha256"] != digest(canonical_json(manifest["files"]))
        or origin["runtime_lock_sha256"] != manifest["runtime_lock_sha256"]
        or origin["wheel_sha256"] != manifest["wheel"]["sha256"]
        or origin["wheel_artifact_id"] != manifest["wheel"]["artifact_id"]
        or schema["units"]
        != [{key: row[key] for key in ("version", "checksum")} for row in manifest["units"]]
    ):
        raise ValueError("application_installation_context_capture")
