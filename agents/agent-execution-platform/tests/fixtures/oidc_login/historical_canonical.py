"""Declare canonical prior data using only the sealed version1-3 product code.

The original sparse producer remains unchanged for malformed-history rejection.
This process never imports the current product or performs its migration steps.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import sys
from pathlib import Path

PRODUCER_SHA256 = "c211feb6242fa007603ca7860e4aa815d12cc0f777cbf5f833f39194ebb9a883"


def produce(request_path):
    root = Path(__file__).resolve().parent / "historical_v1_3"
    helper = root / "produce.py"
    if helper.is_symlink() or hashlib.sha256(helper.read_bytes()).hexdigest() != PRODUCER_SHA256:
        raise ValueError("Retained producer helper changed")
    spec = importlib.util.spec_from_file_location("retained_producer", helper)
    if spec is None or spec.loader is None:
        raise ValueError("Retained producer helper unavailable")
    retained = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(retained)
    manifest = json.loads((root / "manifest.json").read_text())
    for relative, expected in manifest["files"].items():
        path = root / relative
        if (
            path.is_symlink()
            or not path.resolve().is_relative_to(root)
            or hashlib.sha256(path.read_bytes()).hexdigest() != expected
        ):
            raise ValueError("Historical source closure changed")
    request = json.loads(retained.protected_read(request_path, 65536))
    if set(request) != {
        "migration_urls",
        "bindings",
        "legacy_file",
        "key_file",
        "identity",
        "outcome",
        "records",
    }:
        raise ValueError("Historical input shape is invalid")
    for field in ("legacy_file", "key_file", "outcome"):
        if Path(request[field]).parent != Path(request_path).parent:
            raise ValueError("Historical file escaped its owned directory")

    sys.path[:0] = [str(root / "src"), str(root / "deployment/src")]
    from aep_deployment.foundation import seed_identity_fixture

    from ai_support.contracts import ContractRegistry
    from ai_support.db.migrate import migrate

    def assert_retained_imports():
        for name, module in tuple(sys.modules.items()):
            if name in ("ai_support", "aep_deployment") or name.startswith(
                ("ai_support.", "aep_deployment.")
            ):
                path = Path(module.__file__).resolve()
                relative = path.relative_to(root).as_posix()
                if (
                    relative not in manifest["files"]
                    or hashlib.sha256(path.read_bytes()).hexdigest() != manifest["files"][relative]
                ):
                    raise ValueError("Historical producer imported an unbound module")

    assert_retained_imports()
    records = request["records"]
    if len(records["identity_providers"]) != 1:
        raise ValueError("One declared historical provider required")
    provider = records["identity_providers"][0]
    registry = ContractRegistry()
    registry.validate("FederationConnection", provider["connection"])
    registry.validate("OIDCProviderProfile", provider["profile"])
    identity, connection, profile = request["identity"], provider["connection"], provider["profile"]
    if (
        provider["credential_file"] != request["legacy_file"]
        or connection["tenant_id"] != identity["tenant_id"]
        or connection["identity_provider_id"] != identity["provider_id"]
        or connection["issuer"] != identity["issuer"]
        or connection["issuer"] != profile["issuer"]
        or connection["provider_profile_id"] != profile["profile_id"]
        or connection["revision"] != 7
        or connection["state"] != "disabled"
        or connection["client_id"] is None
        or connection["active_revision"] is not None
        or connection["first_activated_at"] is not None
        or connection["test_receipt_id"] is not None
        or connection["credential"]["status"] != "absent"
        or connection["credential"]["credential_generation"] != 0
    ):
        raise ValueError("Historical snapshot does not match its declared prerequisite")
    key = retained.protected_read(request["key_file"], 32)
    if len(key) != 32:
        raise ValueError("Historical encryption prerequisite is invalid")
    migrate(request["migration_urls"], request["bindings"])
    seed_identity_fixture(
        request["migration_urls"], records, session_secret=key, bindings=request["bindings"]
    )
    key = None
    assert_retained_imports()
    import psycopg
    from psycopg import sql

    with psycopg.connect(request["migration_urls"]["application_db"]) as connection:
        connection.read_only = True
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
        raise SystemExit(1) from None
