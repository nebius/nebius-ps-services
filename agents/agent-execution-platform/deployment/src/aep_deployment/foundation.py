"""Finite deployment compilation and explicit owner-only local fixture setup.

Compilation never activates infrastructure, identity, a model, or agent code.
The fixture seed accepts only identity preconditions, never product results.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import stat
from pathlib import Path
from urllib.parse import urlsplit

import psycopg
import rfc8785
from jsonschema import Draft202012Validator, FormatChecker, ValidationError
from psycopg.types.json import Jsonb

from aep_deployment.domain_storage import validate_bindings

DATA = Path(__file__).parent / "data"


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
    namespaces = list(spec["namespace_bindings"].values())
    if len(set(namespaces)) != len(namespaces):
        raise ValueError("Namespaces overlap")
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
    arguments = parser.parse_args()
    if arguments.profile is None:
        parser.print_help()
        return
    compiled = compile_profile(json.loads(arguments.profile.read_text()))
    print(
        json.dumps({k: v for k, v in compiled.items() if k != "canonical_profile"}, sort_keys=True)
    )


if __name__ == "__main__":
    main()
