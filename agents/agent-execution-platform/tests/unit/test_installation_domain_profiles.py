"""Fixed selectors describe domains and never confer database custody."""

from dataclasses import FrozenInstanceError

import pytest

from ai_support.deployment_control.installation_domain_profiles import (
    PROFILES,
    domain_profile,
    origin_profile,
)


@pytest.mark.parametrize("domain", tuple(PROFILES))
def test_fixed_profiles_and_closed_origin_formats(domain):
    profile = domain_profile(domain)
    origin = {"format": profile.format("database-origin"), **profile.extra_fields}
    assert origin_profile(origin) is profile
    assert profile.runner == "aep." + profile.key + "-schema.v1"
    assert profile.file("schema-authority") == profile.key + "-schema-authority.json"
    with pytest.raises(FrozenInstanceError):
        profile.domain = "other"


@pytest.mark.parametrize(
    "domain", [None, True, 1, {}, [], "application", "knowledge", "other_db", "knowledge_db "]
)
def test_unknown_domain_selector_fails_closed(domain):
    with pytest.raises(ValueError, match="^installation_domain_selector$"):
        domain_profile(domain)


@pytest.mark.parametrize("domain", ["knowledge_db", "memory_db"])
@pytest.mark.parametrize("value", [None, "application_db", "other_db"])
def test_new_origin_needs_exact_domain(domain, value):
    origin = {"format": domain_profile(domain).format("database-origin")}
    if value is not None:
        origin["domain"] = value
    with pytest.raises(ValueError, match="^installation_domain_origin$"):
        origin_profile(origin)


def test_application_format_and_names_are_unchanged():
    profile = domain_profile("application_db")
    assert (profile.target_version, profile.postconditions_version) == (72, 22)
    assert profile.file("database-authority") == "database-authority.json"
    assert profile.file("database-ca") == "database-ca.pem"
    assert profile.file("database-password") == "database-password"
    assert profile.witness_namespace("database") == "database_initializations"
    assert profile.witness_namespace("schema") == "schema_initializations"
    with pytest.raises(ValueError):
        origin_profile({"format": profile.format("database-origin"), "domain": "application_db"})


def test_domain_witnesses_and_custodian_files_do_not_alias():
    for kind in ("database", "schema"):
        assert len({p.witness_namespace(kind) for p in PROFILES.values()}) == 3
    for kind in ("database-authority", "database-ca", "database-password", "schema-authority"):
        assert len({p.file(kind) for p in PROFILES.values()}) == 3
