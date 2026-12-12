"""Explicit synthetic unit/component inputs; never authenticated release evidence."""

from types import SimpleNamespace

from ai_support.contracts import canonical_json
from ai_support.local_operators.journal import digest


def synthetic_projection(origin):
    return {
        "origin": {
            "format": "aep.installation-schema-origin.v1",
            "authority_sha256": "1" * 64,
            "database_origin_sha256": digest(canonical_json(origin)),
            "operation_id": "schema-operation",
            "release_manifest_sha256": "2" * 64,
            "migration_artifact_id": "schema:application-migrations",
            "migration_manifest_sha256": "3" * 64,
            "wheel_artifact_id": "wheel:aep-python",
            "wheel_sha256": "4" * 64,
            "package_files_sha256": "5" * 64,
            "runtime_lock_sha256": "6" * 64,
            "target_version": 62,
            "postconditions_version": 12,
        },
        "units": [{"version": i, "checksum": digest(str(i).encode())} for i in range(1, 63)],
    }


def synthetic_capture(release_sha256):
    projection = synthetic_projection({})
    manifest = {
        "wheel": {"artifact_id": "wheel:aep-python", "sha256": "4" * 64},
        "files": [],
        "runtime_lock_sha256": "6" * 64,
        "target_version": 62,
        "postconditions_version": 12,
        "units": projection["units"],
    }
    return SimpleNamespace(
        release_manifest_sha256=release_sha256,
        migration_artifact_id="schema:application-migrations",
        manifest=canonical_json(manifest),
    )


def schema_authority(database_authority, release_sha256, manifest):
    from ai_support.contracts import strict_json

    value = strict_json(manifest)
    return {
        "format": "aep.installation-schema-authority.v1",
        "database_authority_sha256": digest(canonical_json(database_authority)),
        "operation_id": "schema-operation",
        "release_manifest_sha256": release_sha256,
        "migration_artifact_id": "schema:application-migrations",
        "migration_manifest_sha256": digest(manifest),
        "wheel_artifact_id": value["wheel"]["artifact_id"],
        "wheel_sha256": value["wheel"]["sha256"],
    }
