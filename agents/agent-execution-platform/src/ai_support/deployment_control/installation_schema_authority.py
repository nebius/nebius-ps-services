"""Separate custodian permission and exact authenticated fresh-schema projection."""

from dataclasses import dataclass

from ai_support.contracts import canonical_json, strict_json
from ai_support.local_operators.journal import digest, sha, shape, text

from .installation_domain_profiles import origin_profile
from .installation_intent_state import protected, require

AUTHORITY_FILE = "application-schema-authority.json"
ORIGIN_FIELDS = {
    "format",
    "authority_sha256",
    "database_origin_sha256",
    "operation_id",
    "release_manifest_sha256",
    "migration_artifact_id",
    "migration_manifest_sha256",
    "wheel_artifact_id",
    "wheel_sha256",
    "package_files_sha256",
    "runtime_lock_sha256",
    "target_version",
    "postconditions_version",
}


def validate_projection(value, database_origin):
    """Closed structural join, never dispatch permission."""
    shape(value, {"origin", "units"})
    origin = value["origin"]
    profile = origin_profile(database_origin)
    shape(origin, ORIGIN_FIELDS | set(profile.extra_fields))
    require(origin["format"] == profile.format("schema-origin"))
    require(all(origin[key] == expected for key, expected in profile.extra_fields.items()))
    for key in ORIGIN_FIELDS:
        if key.endswith("_sha256"):
            sha(origin[key])
    for key in ("operation_id", "migration_artifact_id", "wheel_artifact_id"):
        text(origin[key])
    require(origin["database_origin_sha256"] == digest(canonical_json(database_origin)))
    require(origin["operation_id"] != database_origin["operation_id"])
    require(
        type(origin["target_version"]) is int and origin["target_version"] == profile.target_version
    )
    require(
        type(origin["postconditions_version"]) is int
        and origin["postconditions_version"] == profile.postconditions_version
    )
    units = value["units"]
    require(type(units) is list and len(units) == profile.target_version)
    for version, unit in enumerate(units, 1):
        shape(unit, {"version", "checksum"})
        require(type(unit["version"]) is int and unit["version"] == version)
        sha(unit["checksum"])
    return value


@dataclass(frozen=True, slots=True, repr=False)
class _SchemaAuthority:
    database: object
    raw: bytes

    @property
    def value(self):
        return strict_json(self.raw)

    def recheck(self):
        require(
            protected(self.database.root / self.database.profile.file("schema-authority"))
            == self.raw
        )

    def projection(self, database_origin, captured):
        value = self.value
        manifest = strict_json(captured.manifest, max_bytes=2 * 1024**2)
        require(captured.release_manifest_sha256 == value["release_manifest_sha256"])
        require(captured.migration_artifact_id == value["migration_artifact_id"])
        require(digest(captured.manifest) == value["migration_manifest_sha256"])
        require(
            manifest["wheel"]
            == {"artifact_id": value["wheel_artifact_id"], "sha256": value["wheel_sha256"]}
        )
        origin = {
            "format": self.database.profile.format("schema-origin"),
            **self.database.profile.extra_fields,
            "authority_sha256": digest(self.raw),
            "database_origin_sha256": digest(canonical_json(database_origin)),
            **{
                key: value[key]
                for key in (
                    "operation_id",
                    "release_manifest_sha256",
                    "migration_artifact_id",
                    "migration_manifest_sha256",
                    "wheel_artifact_id",
                    "wheel_sha256",
                )
            },
            "package_files_sha256": digest(canonical_json(manifest["files"])),
            "runtime_lock_sha256": manifest["runtime_lock_sha256"],
            "target_version": manifest["target_version"],
            "postconditions_version": manifest["postconditions_version"],
        }
        result = {
            "origin": origin,
            "units": [
                {key: unit[key] for key in ("version", "checksum")} for unit in manifest["units"]
            ],
        }
        return validate_projection(result, database_origin)


def _load(database):
    profile = database.profile
    raw = protected(database.root / profile.file("schema-authority"))
    value = strict_json(raw)
    shape(
        value,
        {
            "format",
            *profile.extra_fields,
            "database_authority_sha256",
            "operation_id",
            "release_manifest_sha256",
            "migration_artifact_id",
            "migration_manifest_sha256",
            "wheel_artifact_id",
            "wheel_sha256",
        },
    )
    require(
        value["format"] == profile.format("schema-authority")
        and raw == canonical_json(value)
        and all(value[key] == expected for key, expected in profile.extra_fields.items())
    )
    for key in value:
        if key.endswith("_sha256"):
            sha(value[key])
    require(value["database_authority_sha256"] == digest(database.raw))
    intent = database.journal.installation.value["intent"]
    require(value["release_manifest_sha256"] == intent["release_sha256"])
    for key in ("operation_id", "migration_artifact_id", "wheel_artifact_id"):
        text(value[key])
    require(
        value["operation_id"]
        not in (
            intent["operation_id"],
            database.journal.value["operation_id"],
            database.value["operation_id"],
        )
    )
    result = _SchemaAuthority(database, raw)
    result.recheck()
    return result
