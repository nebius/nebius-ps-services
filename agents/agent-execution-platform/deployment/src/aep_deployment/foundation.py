"""Finite deployment compilation and explicit owner-only local fixture setup.

Compilation never activates infrastructure, identity, a model, or agent code.
The fixture seed accepts only identity preconditions, never product results.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
from pathlib import Path
from urllib.parse import urlsplit

import psycopg
import rfc8785
from jsonschema import Draft202012Validator, FormatChecker, ValidationError
from psycopg.types.json import Jsonb

from aep_deployment.application_service_storage import validate_profile_binding
from aep_deployment.domain_storage import validate_bindings

DATA = Path(__file__).parent / "data"
_NAMESPACE_ROLES = ("control", "integrations", "data", "temporal", "observability")
_MAX_SAFE_INTEGER = 2**53 - 1


class _StaticNamespaceError(ValueError):
    """Preserve workload selection's namespace diagnostic at the shared owner."""


def _validate_static_namespaces(spec):
    namespaces = spec["namespace_bindings"]
    if len(set(namespaces.values())) != len(namespaces):
        raise ValueError("Namespaces overlap")
    prefix = spec["project_execution"]["namespace_prefix"]
    if re.fullmatch(r"[a-z][a-z0-9-]{0,19}", prefix) is None or any(
        len(name) > 63
        or re.fullmatch(r"[a-z0-9](?:[-a-z0-9]*[a-z0-9])?", name) is None
        or name == prefix
        or name.startswith(prefix + "-")
        for name in namespaces.values()
    ):
        raise _StaticNamespaceError("Invalid static namespace binding")


def _namespace_resource_quotas(spec):
    """Render declared namespace ceilings; never infer capacity or allocation."""
    result = []
    for role in _NAMESPACE_ROLES:
        allocation = spec["namespace_quotas"][role]
        quantities = [
            *allocation["requests"].values(),
            *allocation["limits"].values(),
            *(
                allocation[key]
                for key in (
                    "nonterminal_pods",
                    "job_objects",
                    "persistent_volume_claims",
                    "requested_storage_bytes",
                )
            ),
        ]
        if any(
            type(value) is not int or not 0 <= value <= _MAX_SAFE_INTEGER for value in quantities
        ):
            raise ValueError("Namespace quota requires exact safe integers")
        hard = {}
        for field, resource, suffix in (
            ("cpu_millicores", "cpu", "m"),
            ("memory_bytes", "memory", ""),
            ("ephemeral_bytes", "ephemeral-storage", ""),
        ):
            if allocation["requests"][field] > allocation["limits"][field]:
                raise ValueError("Namespace quota requests exceed limits")
            for kind in ("requests", "limits"):
                hard[kind + "." + resource] = str(allocation[kind][field]) + suffix
        for field, resource in (
            ("nonterminal_pods", "pods"),
            ("job_objects", "count/jobs.batch"),
            ("persistent_volume_claims", "persistentvolumeclaims"),
            ("requested_storage_bytes", "requests.storage"),
        ):
            hard[resource] = str(allocation[field])
        result.append(
            {
                "apiVersion": "v1",
                "kind": "ResourceQuota",
                "metadata": {
                    "name": "aep-foundation-quota",
                    "namespace": spec["namespace_bindings"][role],
                },
                "spec": {"hard": hard},
            }
        )
    return result


def compile_profile(profile):
    schema = json.loads((DATA / "domain.schema.json").read_text())
    try:
        Draft202012Validator(
            {**schema, "$ref": "#/$defs/DeploymentProfile"}, format_checker=FormatChecker()
        ).validate(profile)
        content = rfc8785.dumps(profile)
    except (ValidationError, ValueError, TypeError) as exc:
        raise ValueError("Invalid deployment profile") from exc
    spec = profile["spec"]
    services = validate_profile_binding(profile)
    databases = validate_bindings(spec["domain_databases"])
    capacity = spec["capacity"]
    if (
        sum(row["pool_limit"] for row in databases.values())
        + capacity["reserved_critical_connections"]
        > capacity["application_pool_limit"]
    ):
        raise ValueError("Domain pools exceed the shared cluster connection budget")
    if set(databases) != {"application", "knowledge", "memory"}:
        raise ValueError("Three domains required")
    for field in (
        "database_name",
        "owner_role",
        "runtime_role",
        "migration_role",
        "migration_ledger",
        "object_namespace",
        "runtime_secret_ref",
        "migration_secret_ref",
    ):
        if len({row[field] for row in databases.values()}) != 3:
            raise ValueError("Domain identities must be distinct")
    all_roles = [
        row[field]
        for row in databases.values()
        for field in ("owner_role", "runtime_role", "migration_role")
    ]
    if len(set(all_roles)) != len(all_roles):
        raise ValueError("Database authority must be separate")
    for row in databases.values():
        if (
            type(row["pool_limit"]) is not int
            or row["pool_limit"] <= 0
            or row["runtime_database_access"] != [row["database_name"]]
            or row["migration_database_access"] != [row["database_name"]]
        ):
            raise ValueError("Unsafe domain pool or authority")
    _validate_static_namespaces(spec)
    quotas = _namespace_resource_quotas(spec)
    origin = urlsplit(spec["public_origin"])
    if (
        origin.scheme != "https"
        or not origin.hostname
        or origin.username
        or origin.password
        or origin.query
        or origin.fragment
        or origin.path not in ("", "/")
    ):
        raise ValueError("Public origin requires HTTPS")
    return {
        "qualified_for_runtime": False,
        "domain_databases": json.loads(json.dumps(databases)),
        "application_service_database_binding": services,
        "namespace_resource_quotas": quotas,
        "canonical_profile": content,
        "profile_sha256": hashlib.sha256(content).hexdigest(),
        "unavailable_capabilities": [
            "model",
            "temporal",
            "kubernetes",
            "cnpg",
            "redis",
            "agent_runtime",
        ],
    }


def _credential(path):
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, "rb") as stream:
        before = os.fstat(stream.fileno())
        if (
            not stat.S_ISREG(before.st_mode)
            or before.st_nlink != 1
            or before.st_mode & 0o077
            or before.st_uid != os.getuid()
            or before.st_size > 8192
        ):
            raise ValueError("Credential requires a protected regular runtime file")
        value = stream.read(8193)
        after = os.fstat(stream.fileno())
        if len(value) > 8192 or (before.st_size, before.st_mtime_ns, before.st_ctime_ns) != (
            after.st_size,
            after.st_mtime_ns,
            after.st_ctime_ns,
        ):
            raise ValueError("Credential changed")
        return value.decode()


def seed_identity_fixture(database_urls, records, *, bindings):
    allowed = {
        "schema_version",
        "tenants",
        "principals",
        "identity_providers",
        "groups",
        "group_memberships",
        "role_assignments",
    }
    if set(records) != allowed or records["schema_version"] != 1:
        raise ValueError("Only explicit identity fixture preconditions are supported")
    schema = json.loads((DATA / "domain.schema.json").read_text())
    for item in records["identity_providers"]:
        if set(item) != {"connection", "profile", "credential_location"}:
            raise ValueError("Only credential metadata and location may be seeded")
        Draft202012Validator(
            {**schema, "$ref": "#/$defs/FederationConnection"}, format_checker=FormatChecker()
        ).validate(item["connection"])
        location = item["credential_location"]
        if location is not None and (
            not isinstance(location, dict)
            or set(location) != {"namespace", "name", "uid", "credential_generation", "data_keys"}
            or any(
                not isinstance(location[key], str) or not location[key]
                for key in ("namespace", "name", "uid")
            )
            or type(location["credential_generation"]) is not int
            or location["credential_generation"] < 0
            or location["credential_generation"]
            != item["connection"]["credential"]["credential_generation"]
            or not isinstance(location["data_keys"], dict)
            or set(location["data_keys"]) != {"client_secret"}
            or not isinstance(location["data_keys"]["client_secret"], str)
            or not location["data_keys"]["client_secret"]
        ):
            raise ValueError("Invalid credential location metadata")
    bindings = validate_bindings(bindings)
    if set(database_urls) != {"application_db", "knowledge_db", "memory_db"}:
        raise ValueError("Three scoped migration bindings required")
    binding = bindings["application"]
    with psycopg.connect(database_urls["application_db"]) as db:
        row = db.execute(
            "SELECT current_user,current_database(),rolsuper,rolbypassrls FROM pg_roles WHERE rolname=current_user"
        ).fetchone()
        if (
            row is None
            or row[0] != binding["migration_role"]
            or row[1] != "application_db"
            or row[2]
            or row[3]
        ):
            raise ValueError("Fixture setup requires the scoped migration identity")
        from psycopg import sql

        db.execute(sql.SQL("SET LOCAL ROLE {}").format(sql.Identifier(binding["owner_role"])))

        def scope(tenant):
            db.execute("SELECT set_config('aep.tenant_id',%s,true)", (tenant,))

        for item in records["tenants"]:
            scope(item["tenant_id"])
            db.execute(
                "INSERT INTO aep.tenants VALUES (%s,%s,%s,%s)",
                (
                    item["tenant_id"],
                    item["slug"],
                    item["display_name"],
                    item["authorization_revision"],
                ),
            )
        for item in records["identity_providers"]:
            connection = item["connection"]
            scope(connection["tenant_id"])
            db.execute(
                "INSERT INTO aep.identity_providers "
                "(tenant_id,identity_provider_id,state,revision,connection,profile,credential_location) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s)",
                (
                    connection["tenant_id"],
                    connection["identity_provider_id"],
                    connection["state"],
                    connection["revision"],
                    Jsonb(connection),
                    Jsonb(item["profile"]),
                    Jsonb(item["credential_location"])
                    if item["credential_location"] is not None
                    else None,
                ),
            )
        for item in records["principals"]:
            scope(item["tenant_id"])
            db.execute(
                "INSERT INTO aep.principals VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                tuple(
                    item[k]
                    for k in (
                        "tenant_id",
                        "principal_id",
                        "identity_provider_id",
                        "issuer",
                        "subject",
                        "email",
                        "display_name",
                        "access_state",
                        "authorization_revision",
                    )
                ),
            )
        for item in records["groups"]:
            scope(item["tenant_id"])
            db.execute(
                "INSERT INTO aep.groups VALUES (%s,%s,%s,%s,%s)",
                (
                    item["tenant_id"],
                    item["group_id"],
                    item["name"],
                    item["owner_scope"]["application_project_id"],
                    item["revision"],
                ),
            )
        for item in records["group_memberships"]:
            scope(item["tenant_id"])
            db.execute(
                "INSERT INTO aep.group_memberships VALUES (%s,%s,%s,%s)",
                tuple(item[k] for k in ("tenant_id", "group_id", "user_id", "revision")),
            )
        for item in records["role_assignments"]:
            scope(item["tenant_id"])
            db.execute(
                "INSERT INTO aep.role_assignments VALUES (%s,%s,%s,%s,%s,%s)",
                (
                    item["tenant_id"],
                    item["assignment_id"],
                    item["group_id"],
                    item["role_id"],
                    item["scope"]["application_project_id"],
                    item["revision"],
                ),
            )


def main():
    parser = argparse.ArgumentParser(
        description="Compile a finite foundation profile; no runtime activation."
    )
    parser.add_argument("profile", nargs="?", type=Path, help="Canonical DeploymentProfile JSON")
    parser.add_argument(
        "--release-manifest", type=Path, help="Local ReleaseManifest JSON (no fetch)"
    )
    parser.add_argument("--resource-profile-id", help="Explicit runtime resource profile ID")
    parser.add_argument(
        "--runtime-content-output", type=Path, help="Atomic unqualified C-21 JSON output"
    )
    arguments = parser.parse_args()
    render = (
        arguments.release_manifest,
        arguments.resource_profile_id,
        arguments.runtime_content_output,
    )
    if any(x is not None for x in render):
        if arguments.profile is None or not all(x is not None for x in render):
            parser.error("rendering requires a profile and all three runtime-content options")
        from aep_deployment.runtime_templates import (
            compile_runtime_content,
            publish_runtime_content,
            read_input,
            reject_output_aliases,
        )

        try:
            reject_output_aliases(
                arguments.runtime_content_output, (arguments.profile, arguments.release_manifest)
            )
            result = compile_runtime_content(
                profile_bytes=read_input(arguments.profile),
                release_manifest_bytes=read_input(arguments.release_manifest),
                resource_profile_id=arguments.resource_profile_id,
            )
            publish_runtime_content(arguments.runtime_content_output, result)
        except (ValueError, OSError):
            parser.error("runtime-content compilation failed; output was not published")
        print(json.dumps({"sha256": result.sha256, "qualified_for_runtime": False}, sort_keys=True))
        return
    if arguments.profile is None:
        parser.print_help()
        return
    compiled = compile_profile(json.loads(arguments.profile.read_text()))
    print(
        json.dumps({k: v for k, v in compiled.items() if k != "canonical_profile"}, sort_keys=True)
    )


if __name__ == "__main__":
    main()
