"""Detached funding content only; parsing and hash joins confer no authority."""

from ai_support.contracts import canonical_json, strict_json

from . import budget_allocation_authority as observation
from . import budget_allocation_records as publisher
from .budget_allocation_authority import _closed, _nat, _require, _sha, _text, _utc6
from .configuration_inputs import digest

FUNDING_PURPOSE_FILE = "application-domain-funding-authority.json"
_LITERALS = {
    "format": "aep.installation-application-domain-funding.v1",
    "purpose": "application-domain-funding-v1",
    "profile": "c10-application-allocation-v1",
}
_FIELDS = [
    "format",
    "deployment_id",
    "domain",
    "tenant_id",
    "publication_operation_id",
    "publication_request_sha256",
    "publisher_authority_sha256",
    "funding_authority_sha256",
    "joint_custody_authority_sha256",
    "origin",
    "policy_id",
    "policy_revision",
    "policy_sha256",
    "global_policy_sha256",
    "window_id",
    "window_start",
    "window_end",
    "recovery_generation",
    "allocation_fence",
    "source_import",
    "limits",
]
_SHARED = [
    "deployment_id",
    "tenant_id",
    "domain",
    "policy_id",
    "policy_revision",
    "policy_sha256",
    "global_policy_sha256",
    "window_id",
    "window_start",
    "window_end",
    "recovery_generation",
    "source_import",
]
_INPUT_ERRORS = (ValueError, TypeError, KeyError, UnicodeError, RecursionError, OverflowError)


def _decode(raw, limit=8192):
    _require(type(raw) is bytes and 0 < len(raw) <= limit)
    value = strict_json(raw, max_bytes=limit)
    _require(canonical_json(value) == raw)
    return value


def funding_purpose(raw: bytes) -> dict:
    """Parse the separate purpose, retaining the existing intrinsic grammar."""
    try:
        value = _closed(_decode(raw, 1024**2), observation._FIELDS)
        _require(all(value[key] == expected for key, expected in _LITERALS.items()))
        # Apply the shared grammar to the actual carrier. Rewriting literals
        # would change its size and incorrectly reject valid boundary records.
        publisher.operation(value["operation_id"])
        publisher.installation_id(value["installation_operation_id"])
        for name in observation._FIELDS:
            if name.endswith("_sha256"):
                _sha(value[name])
        for item in _closed(
            value["identity"],
            (
                "deployment_id",
                "environment_id",
                "recovery_generation",
            ),
        ).values():
            _text(item)
        for name in ("authority_id", "window_id"):
            _text(value[name])
        _require(_utc6(value["window_start"]) < _utc6(value["window_end"]))
        sources = value["review_sources"]
        _require(type(sources) is list and 1 <= len(sources) <= 256)
        previous = None
        for source in sources:
            _closed(
                source, ("source_environment_id", "repository_binding_id", "review_policy_digest")
            )
            key = canonical_json(
                [
                    _text(source["source_environment_id"]),
                    _text(source["repository_binding_id"], nul=True),
                    _sha(source["review_policy_digest"]),
                ]
            )
            _require(previous is None or previous < key)
            previous = key
        return value
    except _INPUT_ERRORS:
        raise ValueError("application_funding_record_input") from None


def _common_original(value):
    """Shared intrinsic fields; callers independently close their full shape."""
    for name in ("deployment_id", "tenant_id", "policy_id", "window_id", "recovery_generation"):
        _text(value[name])
    _require(value["domain"] == "application_db")
    _require(_nat(value["policy_revision"]) == 1)
    for name in ("policy_sha256", "global_policy_sha256"):
        _sha(value[name])
    _require(_utc6(value["window_start"]) < _utc6(value["window_end"]))
    source = _closed(value["source_import"], ("environment_id", "generation", "record_sha256"))
    _text(source["environment_id"])
    publisher.positive(source["generation"])
    _sha(source["record_sha256"])
    publisher.vec4(value["limits"])


def allocation_original(raw: bytes) -> dict:
    try:
        value = _closed(_decode(raw), _FIELDS)
        _require(value["format"] == "aep.application-domain-allocation-original.v1")
        _common_original(value)
        publisher.operation(value["publication_operation_id"])
        for name in (
            "publication_request_sha256",
            "publisher_authority_sha256",
            "funding_authority_sha256",
            "joint_custody_authority_sha256",
        ):
            _sha(value[name])
        origin = _closed(value["origin"], publisher.ORIGIN_FIELDS)
        publisher.installation_id(origin["installation_operation_id"])
        for name in publisher.ORIGIN_FIELDS[1:]:
            _sha(origin[name])
        _require(_nat(value["allocation_fence"]) == 1)
        return value
    except _INPUT_ERRORS:
        raise ValueError("application_funding_record_input") from None


def allocation_original_sha256(raw: bytes) -> str:
    allocation_original(raw)
    return digest(raw)


def validate_allocation_record_links(
    raw: bytes,
    *,
    raw_publisher_purpose: bytes,
    raw_funding_purpose: bytes,
    raw_publish_command: bytes,
) -> None:
    """Compare complete canonical content; never authenticate custody or review."""
    try:
        value = allocation_original(raw)
        publishing = publisher.purpose(raw_publisher_purpose)
        funding = funding_purpose(raw_funding_purpose)
        command = publisher.command(raw_publish_command)
        common = (
            *publisher.ORIGIN_FIELDS,
            "identity",
            "global_policy_sha256",
            "window_id",
            "window_start",
            "window_end",
        )
        _require(all(publishing[name] == funding[name] for name in common))
        _require(value["publisher_authority_sha256"] == digest(raw_publisher_purpose))
        _require(value["funding_authority_sha256"] == digest(raw_funding_purpose))
        _require(value["origin"] == {name: publishing[name] for name in publisher.ORIGIN_FIELDS})
        _require(value["deployment_id"] == publishing["identity"]["deployment_id"])
        _require(value["recovery_generation"] == publishing["identity"]["recovery_generation"])
        _require(
            all(
                value[name] == publishing[name]
                for name in ("global_policy_sha256", "window_id", "window_start", "window_end")
            )
        )
        _require(command["action"] == "publish")
        _require(command["authority_sha256"] == digest(raw_publisher_purpose))
        _require(value["publication_operation_id"] == command["operation_id"])
        _require(value["publication_request_sha256"] == digest(raw_publish_command))
        subject = command["subject"]
        _require(
            all(
                subject[name] == value[name]
                for name in ("tenant_id", "policy_id", "policy_revision", "policy_sha256")
            )
        )
        _require(
            value["source_import"]
            == {
                "environment_id": subject["source_environment_id"],
                "generation": subject["import_generation"],
                "record_sha256": subject["import_sha256"],
            }
        )
    except _INPUT_ERRORS:
        raise ValueError("application_funding_record_join") from None
