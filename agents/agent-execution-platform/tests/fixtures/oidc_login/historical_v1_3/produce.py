"""Run only the retained historical product producer in a separate -I process.

This establishes an explicitly declared prior database prerequisite, never a
successful current migration, login/JIT result or Secret binding. The caller
must already hold the exact runtime admission and independently bind all target
URLs to its owned allocation. No credential value is printed or returned.
"""

from __future__ import annotations

import hashlib
import json
import os
import stat
import sys
from pathlib import Path


def protected_read(path, limit):
    path = Path(path)
    if not path.is_absolute() or path.is_symlink():
        raise ValueError("Protected absolute file required")
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, "rb") as handle:
        before = os.fstat(handle.fileno())
        if (
            not stat.S_ISREG(before.st_mode)
            or before.st_uid != os.getuid()
            or stat.S_IMODE(before.st_mode) != 0o600
            or before.st_nlink != 1
            or before.st_size > limit
        ):
            raise ValueError("Protected input is unsafe")
        raw = handle.read(limit + 1)
        after = os.fstat(handle.fileno())

        def identity(value):
            return (
                value.st_dev,
                value.st_ino,
                value.st_mode,
                value.st_uid,
                value.st_nlink,
                value.st_size,
                value.st_mtime_ns,
                value.st_ctime_ns,
            )

        if (
            len(raw) > limit
            or identity(before) != identity(after)
            or identity(after) != identity(path.lstat())
        ):
            raise ValueError("Protected input changed")
        return raw


def produce(request_path):
    root = Path(__file__).resolve().parent
    manifest = json.loads((root / "manifest.json").read_text())
    for relative, expected in manifest["files"].items():
        path = root / relative
        if path.is_symlink() or not path.resolve().is_relative_to(root):
            raise ValueError("Historical source escaped its closure")
        if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise ValueError("Historical source changed")
    request = json.loads(protected_read(request_path, 65536))
    if set(request) != {
        "migration_urls",
        "bindings",
        "legacy_file",
        "key_file",
        "identity",
        "outcome",
    }:
        raise ValueError("Historical input shape is invalid")
    directory = Path(request_path).parent
    for field in ("legacy_file", "key_file", "outcome"):
        if Path(request[field]).parent != directory:
            raise ValueError("Historical file escaped its owned directory")
    sys.path[:0] = [str(root / "src"), str(root / "deployment/src")]
    from aep_deployment.foundation import seed_identity_fixture

    from ai_support.db.migrate import migrate

    # Package initializers and transitive imports must also come from this tree.
    for name, module in tuple(sys.modules.items()):
        if (
            name == "ai_support"
            or name.startswith("ai_support.")
            or name == "aep_deployment"
            or name.startswith("aep_deployment.")
        ):
            path = Path(module.__file__).resolve()
            relative = path.relative_to(root).as_posix()
            if (
                relative not in manifest["files"]
                or hashlib.sha256(path.read_bytes()).hexdigest() != manifest["files"][relative]
            ):
                raise ValueError("Historical producer imported an unbound module")
    migrate(request["migration_urls"], request["bindings"])
    identity = request["identity"]
    if set(identity) != {"tenant_id", "provider_id", "principal_id", "issuer", "subject"}:
        raise ValueError("Historical prerequisite identity is invalid")
    key = protected_read(request["key_file"], 32)
    if len(key) != 32:
        raise ValueError("Historical encryption prerequisite is invalid")
    records = {
        "schema_version": 1,
        "tenants": [
            {
                "tenant_id": identity["tenant_id"],
                "slug": identity["tenant_id"],
                "display_name": "Declared historical prerequisite",
                "authorization_revision": 31,
            }
        ],
        "identity_providers": [
            {
                "connection": {
                    "tenant_id": identity["tenant_id"],
                    "identity_provider_id": identity["provider_id"],
                    "state": "disabled",
                    "revision": 7,
                },
                "profile": {},
                "credential_file": request["legacy_file"],
            }
        ],
        "principals": [
            {
                "tenant_id": identity["tenant_id"],
                "principal_id": identity["principal_id"],
                "identity_provider_id": identity["provider_id"],
                "issuer": identity["issuer"],
                "subject": identity["subject"],
                "email": "",
                "display_name": "Historical preservation only",
                "access_state": "suspended",
                "authorization_revision": 29,
            }
        ],
        "groups": [],
        "group_memberships": [],
        "role_assignments": [],
    }
    seed_identity_fixture(
        request["migration_urls"], records, session_secret=key, bindings=request["bindings"]
    )
    key = None
    import psycopg

    with psycopg.connect(request["migration_urls"]["application_db"]) as connection:
        connection.read_only = True
        # Migration login does not inherit owner rights: assume the exact owner.
        from psycopg import sql

        connection.execute(
            sql.SQL("SET LOCAL ROLE {}").format(
                sql.Identifier(request["bindings"]["application"]["owner_role"])
            )
        )
        versions = [
            row[0]
            for row in connection.execute(
                "SELECT version FROM aep.application_migrations ORDER BY version"
            )
        ]
    if versions != [1, 2, 3]:
        raise ValueError("Historical migration versions differ")
    with os.fdopen(
        os.open(request["outcome"], os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb"
    ) as handle:
        handle.write(json.dumps({"status": "prepared", "application_versions": versions}).encode())


if __name__ == "__main__":
    try:
        if len(sys.argv) != 2:
            raise ValueError("Exactly one protected request path required")
        produce(sys.argv[1])
    except Exception:
        # Parent retains the terminal exit; no traceback can disclose inputs.
        raise SystemExit(1) from None
