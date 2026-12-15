"""Closed publication-attempt originals; detached bytes never grant effects."""

from dataclasses import dataclass

from ai_support.contracts import canonical_json, strict_json

from .configuration_inputs import (
    PUBLICATION_PROFILE,
    closed,
    digest,
    hex_digest,
    identity,
    integer,
    require,
    timestamp,
)

MAX_PLAN_BYTES = 65536
RELAY_PURPOSE = "model-publication-relay"
EXECUTE_PATH = "/internal/v1/model-publication/execute"
SELECTORS = ("tenant_id", "application_project_id", "operation_id")


def _decode(raw, maximum=MAX_PLAN_BYTES):
    require(type(raw) is bytes and 0 < len(raw) <= maximum, "publication_original_invalid")
    value = strict_json(raw, max_bytes=maximum)
    require(canonical_json(value) == raw, "publication_original_invalid")
    return value


def parse_selector(raw):
    value = closed(_decode(raw, 4096), SELECTORS)
    for item in value.values():
        identity(item)
    return value


def _budget(value, expiry):
    closed(value, ("max_tokens", "max_model_calls", "max_cost_microunits", "deadline"))
    integer(value["max_tokens"])
    require(integer(value["max_model_calls"]) <= 10000)
    integer(value["max_cost_microunits"], 0)
    require(timestamp(value["deadline"]) <= timestamp(expiry))


def parse_template(raw):
    value = closed(
        _decode(raw),
        ("schema_version", "profile", "expires_at", "execution_cutoff", "budget"),
    )
    require(type(value["schema_version"]) is int and value["schema_version"] == 1)
    require(value["profile"] == PUBLICATION_PROFILE)
    _budget(value["budget"], value["expires_at"])
    require(timestamp(value["execution_cutoff"]) <= timestamp(value["budget"]["deadline"]))
    return value


def parse_plan(raw):
    value = closed(
        _decode(raw),
        (
            "schema_version",
            "profile",
            "operation_id",
            "tenant_id",
            "application_project_id",
            "configuration_id",
            "configuration_revision",
            "candidate_digest",
            "context_sha256",
            "template",
            "original",
            "whole_publication",
            "gateway",
            "expires_at",
            "execution_cutoff",
            "budget",
        ),
    )
    require(type(value["schema_version"]) is int and value["schema_version"] == 1)
    require(value["profile"] == PUBLICATION_PROFILE)
    for key in (*SELECTORS, "configuration_id"):
        identity(value[key])
    integer(value["configuration_revision"])
    for key in ("candidate_digest", "context_sha256"):
        hex_digest(value[key])
    template = closed(value["template"], ("artifact_id", "sha256"))
    identity(template["artifact_id"])
    hex_digest(template["sha256"])
    original = closed(
        value["original"],
        (
            "deployment_id",
            "environment_id",
            "import_sha256",
            "configuration_digest",
            "profile_sha256",
            "release_manifest_digest",
            "desired_generation",
            "review_evidence_id",
            "review_policy_digest",
            "policy_sha256",
            "recovery_generation",
        ),
    )
    for key in ("deployment_id", "environment_id", "review_evidence_id", "recovery_generation"):
        identity(original[key])
    integer(original["desired_generation"])
    for key in (
        "import_sha256",
        "configuration_digest",
        "profile_sha256",
        "release_manifest_digest",
        "review_policy_digest",
        "policy_sha256",
    ):
        hex_digest(original[key])
    whole = closed(
        value["whole_publication"],
        (
            "expected_active_digest",
            "expected_active_generation",
            "expected_active_publication_id",
            "mapping_sha256",
            "affected_scopes_sha256",
            "mapping_count",
            "affected_scope_count",
        ),
    )
    predecessor = (
        "expected_active_digest",
        "expected_active_generation",
        "expected_active_publication_id",
    )
    present = [whole[name] is not None for name in predecessor]
    require(all(present) or not any(present))
    if all(present):
        hex_digest(whole["expected_active_digest"])
        integer(whole["expected_active_generation"])
        identity(whole["expected_active_publication_id"])
    for key in ("mapping_sha256", "affected_scopes_sha256"):
        hex_digest(whole[key])
    for key in ("mapping_count", "affected_scope_count"):
        require(integer(whole[key]) <= 256)
    require(whole["affected_scope_count"] <= whole["mapping_count"])
    gateway = closed(
        value["gateway"],
        (
            "registration_id",
            "registration_revision",
            "designation_revision",
            "boot_epoch",
            "boot_id",
        ),
    )
    for key in ("registration_id", "boot_id"):
        identity(gateway[key])
    for key in ("registration_revision", "designation_revision", "boot_epoch"):
        integer(gateway[key])
    _budget(value["budget"], value["expires_at"])
    require(timestamp(value["execution_cutoff"]) <= timestamp(value["budget"]["deadline"]))
    return value


@dataclass(frozen=True, slots=True, repr=False)
class PublicationPlan:
    canonical_bytes: bytes

    def __post_init__(self):
        parse_plan(self.canonical_bytes)

    @property
    def record(self):
        return parse_plan(self.canonical_bytes)

    @property
    def digest(self):
        return digest(self.canonical_bytes)

    def check_time(self, now):
        value = self.record
        require(
            now
            < min(
                timestamp(value["expires_at"]),
                timestamp(value["execution_cutoff"]),
                timestamp(value["budget"]["deadline"]),
            ),
            "publication_original_expired",
        )


@dataclass(frozen=True, slots=True, repr=False)
class PublicationProfile:
    """Startup-selected authenticated template identity, never an HTTP input."""

    template_artifact_id: str
    template_sha256: str

    def __post_init__(self):
        identity(self.template_artifact_id)
        hex_digest(self.template_sha256)
