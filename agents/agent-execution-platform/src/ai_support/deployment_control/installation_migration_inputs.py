"""Authenticated fixed-domain migration capture, never SQL or activation authority."""

from __future__ import annotations

import os
from dataclasses import dataclass

from ai_support._protected_key import check_cancelled
from ai_support.contracts import strict_json
from ai_support.migration_artifacts import (
    MANIFEST_LIMIT,
    WHEEL_LIMIT,
    CapturedMigrationWheel,
    validate_migration_artifact,
)
from ai_support.release_artifacts import _Payloads

from .installation_domain_profiles import domain_profile
from .installation_inputs import _capture, _digest, _pairs
from .installation_verification import _verify_installation_originals


@dataclass(frozen=True, slots=True)
class CapturedMigrations:
    """Observed captured bytes; not a reusable permission to execute migrations."""

    release_manifest_sha256: str
    migration_artifact_id: str
    manifest: bytes
    wheel: CapturedMigrationWheel
    domain: str = "application_db"


def capture_migrations(
    original,
    selection,
    migration_artifact_id,
    wheel_artifact_id,
    cosign,
    *,
    cancel_event,
    domain="application_db",
) -> CapturedMigrations:
    """Require original signatures each time; never accept supplied verification records.

    The caller retains the existing trusted Cosign tool's custody, including any
    cleanup-pending exception. This private synchronous operation joins its work.
    """
    profile = domain_profile(domain)
    original = _capture(original)
    verified = _verify_installation_originals(
        original, selection, cosign, cancel_event=cancel_event
    )
    check_cancelled(cancel_event)
    manifest = strict_json(original.raw_manifest)
    if verified.manifest_sha256 != _digest(original.raw_manifest):
        raise ValueError("installation_migration_release_join")
    artifacts = {row["artifact_id"]: row for row in manifest["artifacts"]}
    if type(migration_artifact_id) is not str or type(wheel_artifact_id) is not str:
        raise ValueError("installation_migration_selector")
    migration, wheel = artifacts.get(migration_artifact_id), artifacts.get(wheel_artifact_id)
    for row, catalog, kind in (
        (migration, profile.catalog_id, "schema"),
        (wheel, "wheel:aep-python", "wheel"),
    ):
        if (
            row is None
            or row["catalog_id"] != catalog
            or row["kind"] != kind
            or row["origin"] != "first_party"
        ):
            raise ValueError("installation_migration_selector")
    if wheel_artifact_id not in migration["dependencies"]:
        raise ValueError("installation_migration_dependency")
    # Both instances must belong to the selected release's artifact dependency closure.
    release = strict_json(verified.release)
    pending = list(release["artifact_bindings"].values())
    selected = set()
    while pending:
        item = pending.pop()
        if item not in selected:
            selected.add(item)
            pending.extend(artifacts[item]["dependencies"])
    if not {migration_artifact_id, wheel_artifact_id} <= selected:
        raise ValueError("installation_migration_release_binding")
    payloads = _Payloads(
        original.artifact_root, _pairs(original.payload_paths, str), cancel_event=cancel_event
    )
    try:
        raw_manifest = payloads.read(
            migration["digest"], bytes_limit=MANIFEST_LIMIT, cancel_event=cancel_event
        )
        raw_wheel = payloads.read(
            wheel["digest"], bytes_limit=WHEEL_LIMIT, cancel_event=cancel_event
        )
    finally:
        os.close(payloads.root)
    captured = validate_migration_artifact(raw_manifest, raw_wheel, wheel_artifact_id, domain)
    check_cancelled(cancel_event)
    return CapturedMigrations(
        verified.manifest_sha256, migration_artifact_id, raw_manifest, captured, domain
    )
