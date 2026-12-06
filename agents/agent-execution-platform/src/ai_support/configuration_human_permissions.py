"""Private installed-vocabulary checks for the authenticating configuration owner.

The facade supplies its bounded authenticated profile/manifest, its captured
packaged resource and the registry carrier from the same reference check. This
pure helper does not establish authentication, current grants or runtime state.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field

from ai_support.contracts import strict_json

_LIMIT = 1024 * 1024


@dataclass(frozen=True, slots=True, repr=False)
class _HumanPermissionCatalog:
    """Immutable private observations, never an authentication or admission grant."""

    artifact_id: str
    catalog_bytes: bytes
    catalog_sha256: str
    packaged_catalog_sha256: str
    qualified_for_runtime: bool = field(default=False, init=False)


def _object(raw: bytes) -> dict:
    try:
        value = strict_json(raw)
        if type(value) is not dict:
            raise ValueError
        return value
    except (ValueError, TypeError, RecursionError, UnicodeError):
        raise ValueError("configuration_human_permissions_json") from None


def _check_human_permission_catalog(
    *,
    profile_bytes: bytes,
    raw_manifest: bytes,
    raw_permission_catalog: bytes,
    packaged_permission_catalog: bytes,
    registry_artifact_id: str,
) -> _HumanPermissionCatalog:
    """Bind exact raw catalog bytes to owner-supplied release and installed inputs.

    No caller-selected path, supplied verification object, canonicalized catalog,
    independent signature verifier or artifact retrieval is accepted here.
    """
    for raw in (
        profile_bytes,
        raw_manifest,
        raw_permission_catalog,
        packaged_permission_catalog,
    ):
        if type(raw) is not bytes or not 0 < len(raw) <= _LIMIT:
            raise ValueError("configuration_human_permissions_bytes")
    if type(registry_artifact_id) is not str or not 1 <= len(registry_artifact_id) <= 512:
        raise ValueError("configuration_human_permissions_carrier")

    profile = _object(profile_bytes)
    manifest = _object(raw_manifest)
    _object(raw_permission_catalog)
    _object(packaged_permission_catalog)
    if raw_permission_catalog != packaged_permission_catalog:
        raise ValueError("configuration_human_permissions_snapshot")
    digest = hashlib.sha256(raw_permission_catalog).hexdigest()
    try:
        declared = profile["spec"]["human_access"]["permission_catalog_digest"]
        if type(declared) is not str or re.fullmatch(r"[a-f0-9]{64}", declared) is None:
            raise ValueError
    except (KeyError, TypeError, ValueError):
        raise ValueError("configuration_human_permissions_profile") from None
    if declared != digest:
        raise ValueError("configuration_human_permissions_digest")

    try:
        artifacts = manifest["artifacts"]
        if type(artifacts) is not list or not 1 <= len(artifacts) <= 200:
            raise ValueError
        identities = set()
        selected = []
        for artifact in artifacts:
            if type(artifact) is not dict:
                raise ValueError
            identity = artifact["artifact_id"]
            if type(identity) is not str or not 1 <= len(identity) <= 512:
                raise ValueError
            if identity in identities:
                raise ValueError
            identities.add(identity)
            if artifact["catalog_id"] == "policy:aep-policy" and artifact["digest"] == digest:
                selected.append(artifact)
        if registry_artifact_id not in identities or len(selected) != 1:
            raise ValueError
        artifact = selected[0]
        if artifact["artifact_id"] == registry_artifact_id or any(
            artifact[key] != expected
            for key, expected in (
                ("kind", "policy"),
                ("origin", "first_party"),
                ("transport", "https"),
                ("digest_kind", "blob"),
            )
        ):
            raise ValueError
    except (KeyError, TypeError, ValueError):
        raise ValueError("configuration_human_permissions_artifact") from None

    return _HumanPermissionCatalog(
        artifact_id=artifact["artifact_id"],
        catalog_bytes=raw_permission_catalog,
        catalog_sha256=digest,
        packaged_catalog_sha256=hashlib.sha256(packaged_permission_catalog).hexdigest(),
    )
