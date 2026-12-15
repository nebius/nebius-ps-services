"""Explicit synthetic unit/component inputs; never authenticated release evidence."""

import copy
from importlib.resources import files
from types import SimpleNamespace

from ai_support.contracts import canonical_json
from ai_support.db.migration_inventory import domain_inventory
from ai_support.deployment_control.installation_domain_profiles import domain_profile
from ai_support.local_operators.journal import digest


def synthetic_projection(origin):
    profile = domain_profile(origin.get("domain", "application_db"))
    units = []
    for unit in domain_inventory(profile.domain):
        inputs = []
        for path in unit.source_paths:
            raw = files("ai_support").joinpath(path.removeprefix("ai_support/")).read_bytes()
            inputs.append({"path": path, "bytes": len(raw), "sha256": digest(raw)})
        units.append(
            {
                "version": unit.version,
                "checksum": digest(
                    canonical_json(
                        {"version": unit.version, "entrypoint": unit.entrypoint, "inputs": inputs}
                    )
                ),
            }
        )
    return {
        "origin": {
            "format": profile.format("schema-origin"),
            **profile.extra_fields,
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
            "target_version": profile.target_version,
            "postconditions_version": profile.postconditions_version,
        },
        # Real source checksums permit catalog mechanics to verify honestly;
        # the surrounding origin and authority remain explicitly synthetic.
        "units": units,
    }


def synthetic_capture(release_sha256):
    projection = synthetic_projection({})
    manifest = {
        "wheel": {"artifact_id": "wheel:aep-python", "sha256": "4" * 64},
        "files": [],
        "runtime_lock_sha256": "6" * 64,
        "target_version": projection["origin"]["target_version"],
        "postconditions_version": projection["origin"]["postconditions_version"],
        "units": projection["units"],
    }
    return SimpleNamespace(
        release_manifest_sha256=release_sha256,
        migration_artifact_id="schema:application-migrations",
        manifest=canonical_json(manifest),
    )


def schema_authority(database_authority, release_sha256, manifest):
    profile = domain_profile(database_authority.get("domain", "application_db"))
    from ai_support.contracts import strict_json

    value = strict_json(manifest)
    return {
        "format": profile.format("schema-authority"),
        **profile.extra_fields,
        "database_authority_sha256": digest(canonical_json(database_authority)),
        "operation_id": profile.key + "-schema-operation",
        "release_manifest_sha256": release_sha256,
        "migration_artifact_id": "schema:application-migrations"
        if profile.domain == "application_db"
        else profile.catalog_id,
        "migration_manifest_sha256": digest(manifest),
        "wheel_artifact_id": value["wheel"]["artifact_id"],
        "wheel_sha256": value["wheel"]["sha256"],
    }


def context_value(payload):
    """Explicit synthetic data with no issuer, connection or dispatch permission."""
    domains = {"application": copy.deepcopy(payload["binding"])}
    for domain in ("knowledge", "memory"):
        binding = copy.deepcopy(payload["binding"])
        for key in (
            "database_name",
            "owner_role",
            "runtime_role",
            "migration_role",
            "object_namespace",
            "migration_ledger",
            "runtime_secret_ref",
            "migration_secret_ref",
        ):
            binding[key] = binding[key].replace("application", domain)
        binding["runtime_database_access"] = [domain + "_db"]
        binding["migration_database_access"] = [domain + "_db"]
        domains[domain] = binding
    scope = payload["origin"]["identity"]
    service = {
        "schema_version": 1,
        "deployment_id": scope["deployment_id"],
        "environment_id": scope["environment_id"],
        "database_name": "application_db",
        "domain_binding_sha256": digest(canonical_json(domains["application"])),
    }
    for prefix in (
        "case_jira_producer",
        "effect_control",
        "case_initial_writer",
        "case_command_control",
    ):
        service.update(
            {
                prefix + "_role": prefix,
                prefix + "_secret_ref": prefix + "-reference",
                prefix + "_database_access": ["application_db"],
                prefix + "_pool_limit": 1,
            }
        )
    return {
        "format": "aep.application-installation-context.v1",
        "profile_sha256": payload["origin"]["profile_sha256"],
        "deployment_id": scope["deployment_id"],
        "environment_id": scope["environment_id"],
        "domain_databases": domains,
        "application_service_database_binding": service,
        "database_origin": copy.deepcopy(payload["origin"]),
        "schema": copy.deepcopy(payload["schema"]),
    }


def synthetic_application_context(payload):
    """Synthetic fixture context; never authenticated original custody."""
    from ai_support.db.application_installation_context import _ApplicationInstallationContext

    return _ApplicationInstallationContext(canonical_json(context_value(payload)))
