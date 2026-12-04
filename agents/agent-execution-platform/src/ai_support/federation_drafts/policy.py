"""Explicit platform approval input for federation candidate operations."""

import hashlib
from types import MappingProxyType

from ai_support.contracts import DATA
from ai_support.oidc_profile import OIDCProfile


def approved_profiles(value, registry):
    if value is None:
        return None
    registry.validate("HumanAccessDeploymentPolicy", value)
    if (
        value["permission_catalog_digest"]
        != hashlib.sha256((DATA / "human-access.json").read_bytes()).hexdigest()
    ):
        raise ValueError("Human permission catalog digest mismatch")
    profiles: dict[str, OIDCProfile] = {}
    for document in value["approved_provider_profiles"]:
        profile = OIDCProfile.from_mapping(document)
        identity = profile.data["profile_id"]
        if identity in profiles:
            raise ValueError("Duplicate approved provider profile")
        profiles[identity] = profile
    return MappingProxyType(profiles)
