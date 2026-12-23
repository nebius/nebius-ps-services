"""Fixed installation selection; none of these descriptions grants authority."""

from dataclasses import dataclass
from types import MappingProxyType

DATABASE_AUTHORITY_FIELDS = frozenset(
    {
        "format",
        "original_authority_sha256",
        "journal_authority_sha256",
        "identity",
        "operation_id",
        "profile_sha256",
        "binding_sha256",
        "target",
    }
)
SCHEMA_AUTHORITY_FIELDS = frozenset(
    {
        "format",
        "database_authority_sha256",
        "operation_id",
        "release_manifest_sha256",
        "migration_artifact_id",
        "migration_manifest_sha256",
        "wheel_artifact_id",
        "wheel_sha256",
    }
)


@dataclass(frozen=True, slots=True)
class DomainProfile:
    domain: str
    key: str
    catalog_id: str
    target_version: int
    postconditions_version: int

    @property
    def inventory_resource(self):
        return "data/" + self.key + "-migrations.json"

    @property
    def manifest_format(self):
        return "aep." + self.key + "-migrations.v1"

    @property
    def inventory_format(self):
        return "aep." + self.key + "-migration-inventory.v1"

    @property
    def runner(self):
        return "aep." + self.key + "-schema.v1"

    def format(self, kind):
        if kind not in {
            "database-authority",
            "database-origin",
            "schema-authority",
            "schema-origin",
            "database-witness",
            "schema-witness",
        }:
            raise ValueError("installation_domain_format")
        prefix = "" if self.domain == "application_db" else self.key + "-"
        return "aep." + prefix + "installation-" + kind + ".v1"

    def file(self, kind):
        suffixes = {
            "database-authority": ".json",
            "database-ca": ".pem",
            "database-password": "",
            "schema-authority": ".json",
        }
        if kind not in suffixes:
            raise ValueError("installation_domain_file")
        prefix = (
            self.key + "-" if self.domain != "application_db" or kind == "schema-authority" else ""
        )
        return prefix + kind + suffixes[kind]

    def witness_namespace(self, kind):
        if kind not in {"database", "schema"}:
            raise ValueError("installation_domain_witness")
        prefix = "" if self.domain == "application_db" else self.key + "_"
        return prefix + kind + "_initializations"

    @property
    def extra_fields(self):
        return {} if self.domain == "application_db" else {"domain": self.domain}


PROFILES = MappingProxyType(
    {
        "application_db": DomainProfile(
            "application_db", "application", "schema:aep-schema", 72, 22
        ),
        "knowledge_db": DomainProfile(
            "knowledge_db", "knowledge", "schema:aep-knowledge-schema", 3, 2
        ),
        "memory_db": DomainProfile("memory_db", "memory", "schema:aep-memory-schema", 3, 2),
    }
)


def domain_profile(domain):
    if type(domain) is not str or domain not in PROFILES:
        raise ValueError("installation_domain_selector")
    return PROFILES[domain]


def origin_profile(origin):
    """Choose only a closed known origin format, then require its exact domain."""
    if type(origin) is not dict:
        raise ValueError("installation_domain_origin")
    for profile in PROFILES.values():
        if origin.get("format") == profile.format("database-origin"):
            if profile.extra_fields:
                if origin.get("domain") != profile.domain:
                    break
            elif "domain" in origin:
                break
            return profile
    raise ValueError("installation_domain_origin")
