"""Closed diagnostic records; decoding never authenticates a capability issuer.

Only the existing controlled transport is represented. Signed runtime declarations
and observed synthetic executor bytes cannot stand in for executing model proof.
The existing PromptCacheCapabilities digest contract is intentionally untouched.
"""

import hashlib
from dataclasses import dataclass

from ai_support.contracts import canonical_json, strict_json
from ai_support.model_configurations.policy import unavailable_views
from ai_support.model_configurations.qualification import (
    PROFILE,
    _integer,
    _object,
    _sha,
    _text,
    _time,
)
from ai_support.model_usage import check_model_usage

MAX_BYTES = 65536
EVIDENCE_CLASS = "controlled_synthetic_transport"
BLOCKERS = (
    "model_allocation_original_unavailable",
    "model_execution_original_unavailable",
    "model_gateway_execution_original_unavailable",
    "model_settings_and_cache_unobserved",
)
_TOKEN = object()


def _require(condition):
    if not condition:
        raise ValueError("Model capability diagnostic rejected")


def _hash(value):
    return hashlib.sha256(canonical_json(value)).hexdigest()


def _read(raw, kind):
    _require(type(raw) is bytes and 0 < len(raw) <= MAX_BYTES)
    try:
        value = strict_json(raw, max_bytes=MAX_BYTES)
        pending = [(value, 0)]
        count = 0
        while pending:
            item, depth = pending.pop()
            count += 1
            _require(depth <= 16 and count <= 4096)
            if type(item) is dict:
                for key, child in item.items():
                    _text(key)
                    pending.append((child, depth + 1))
            elif type(item) is list:
                pending.extend((child, depth + 1) for child in item)
            elif type(item) is str:
                _text(item)
            elif type(item) is int:
                _integer(item, 0)
            else:
                _require(item is None)
        _require(type(value) is dict and canonical_json(value) == raw)
        _require(value.get("schema_version") == 1 and value.get("kind") == kind)
        return value
    except RecursionError:
        raise ValueError("Model capability diagnostic rejected") from None


@dataclass(frozen=True, slots=True, repr=False, init=False)
class CapabilityRecord:
    """Detached immutable diagnostic bytes; not live custody or model eligibility."""

    canonical_bytes: bytes

    def __init__(self, token, raw):
        _require(token is _TOKEN)
        object.__setattr__(self, "canonical_bytes", raw)

    @property
    def digest(self):
        return hashlib.sha256(self.canonical_bytes).hexdigest()

    @property
    def record(self):
        return strict_json(self.canonical_bytes, max_bytes=MAX_BYTES)


def decode_capability_subject(raw: bytes) -> CapabilityRecord:
    value = _object(
        _read(raw, "model_capability_subject"),
        "schema_version kind qualification_profile tenant_id application_project_id "
        "deployment_id environment_id configuration connection profile release request",
    )
    _require(value["qualification_profile"] == PROFILE)
    for key in ("tenant_id", "application_project_id", "deployment_id", "environment_id"):
        _text(value[key])
    config = _object(value["configuration"], "configuration_id revision candidate_digest")
    _text(config["configuration_id"])
    _integer(config["revision"])
    _sha(config["candidate_digest"])
    connection = _object(
        value["connection"],
        "connection_id revision owner_project_id credential_connection_id credential_generation "
        "grant_id grant_revision",
    )
    for key in ("connection_id", "owner_project_id", "credential_connection_id"):
        _text(connection[key])
    _integer(connection["revision"])
    _require(connection["owner_project_id"] == value["application_project_id"])
    _require(
        all(
            connection[key] is None
            for key in ("credential_generation", "grant_id", "grant_revision")
        )
    )
    profile = _object(
        value["profile"],
        "provider_profile_id provider_revision model_profile_id model_profile_digest model_id "
        "protocol effective_binding_sha256 provider_binding_digest authentication_profile_id "
        "authentication_profile_digest auth_profile",
    )
    for key in (
        "provider_profile_id",
        "provider_revision",
        "model_profile_id",
        "model_id",
        "authentication_profile_id",
    ):
        _text(profile[key])
    for key in (
        "model_profile_digest",
        "effective_binding_sha256",
        "provider_binding_digest",
        "authentication_profile_digest",
    ):
        _sha(profile[key])
    _require(profile["protocol"] == "responses" and profile["auth_profile"] == "none")
    release = _object(
        value["release"],
        "release_manifest_digest configuration_digest generation profile_sha256 schema_sha256 "
        "import_receipt_sha256 wire_contract_id wire_contract_digest request_schema_sha256 "
        "event_schema_sha256 execution_policy_sha256 client_tool_manifest_sha256 "
        "declared_runtime_digest runtime_lock_sha256 adapter_digest serializer_digest",
    )
    _text(release["wire_contract_id"])
    _integer(release["generation"])
    for key in set(release) - {
        "generation",
        "wire_contract_id",
        "adapter_digest",
        "serializer_digest",
    }:
        _sha(release[key])
    _require(release["adapter_digest"] is None and release["serializer_digest"] is None)
    request = _object(
        value["request"],
        "request_sha256 fixture_manifest_id fixture_manifest_sha256 target_binding_id "
        "fixture_implementation_sha256 executor_implementation_sha256",
    )
    for key in ("fixture_manifest_id", "target_binding_id"):
        _text(request[key])
    for key in set(request) - {"fixture_manifest_id", "target_binding_id"}:
        _sha(request[key])
    return CapabilityRecord(_TOKEN, raw)


def _usage(value):
    value, _ = check_model_usage(value)
    _require(value["availability"] == "complete" and value["billing_basis"] == "token")
    _require(value["cache_write_input_tokens"] == 0 and value["cache_write_breakdown"] == [])
    _require(value["billed_cost_microunits"] == 0)
    _text(value["provider_receipt_ref"])
    for key in ("pricing_revision", "provider_receipt_ref"):
        if value[key] is not None:
            _text(value[key])


def decode_capability_observation(raw: bytes) -> CapabilityRecord:
    value = _object(
        _read(raw, "model_capability_observation"),
        "schema_version kind evidence_class subject_digest qualification_id qualification_digest "
        "operation_id verification_id reservation_id attempt_id request_id completion_digest "
        "claim_digest verifier_report_digest executor_transcript_digest independent_observations_digest "
        "verifier cases authority admitted_at claimed_at started_at finished_at verified_at completed_at execution_deadline "
        "qualification_valid_until grant_expires_at budget_deadline valid_until usage execution",
    )
    _require(value["evidence_class"] == EVIDENCE_CLASS)
    for key in (
        "qualification_id",
        "operation_id",
        "verification_id",
        "reservation_id",
        "attempt_id",
        "request_id",
    ):
        _text(value[key])
    for key in (
        "subject_digest",
        "qualification_digest",
        "completion_digest",
        "claim_digest",
        "verifier_report_digest",
        "executor_transcript_digest",
        "independent_observations_digest",
    ):
        _sha(value[key])
    verifier = _object(value["verifier"], "profile version implementation_sha256")
    _require(verifier["profile"] == PROFILE and verifier["version"] == 1)
    _sha(verifier["implementation_sha256"])
    cases = value["cases"]
    _require(type(cases) is list and len(cases) == 1)
    case = _object(
        cases[0],
        "case_id request_sha256 response_sha256 executor_report_sha256 independent_report_sha256",
    )
    _text(case["case_id"])
    for key in set(case) - {"case_id"}:
        _sha(case[key])
    _require(case["executor_report_sha256"] == value["executor_transcript_digest"])
    _require(case["independent_report_sha256"] == value["independent_observations_digest"])
    authority = _object(
        value["authority"],
        "principal_id principal_revision tenant_revision project_revision authentication_provider_id authentication_provider_revision recovery_generation",
    )
    for key in ("principal_id", "authentication_provider_id", "recovery_generation"):
        _text(authority[key])
    for key in set(authority) - {
        "principal_id",
        "authentication_provider_id",
        "recovery_generation",
    }:
        _integer(authority[key], 0)
    times = {
        key: _time(value[key])
        for key in (
            "admitted_at",
            "claimed_at",
            "started_at",
            "finished_at",
            "verified_at",
            "completed_at",
            "execution_deadline",
            "qualification_valid_until",
            "grant_expires_at",
            "budget_deadline",
            "valid_until",
        )
    }
    _require(
        times["admitted_at"]
        <= times["claimed_at"]
        <= times["started_at"]
        <= times["finished_at"]
        < times["execution_deadline"]
        <= times["grant_expires_at"]
    )
    _require(times["finished_at"] <= times["verified_at"] <= times["completed_at"])
    _require(times["execution_deadline"] <= times["budget_deadline"])
    _require(
        times["valid_until"]
        == min(
            times[key]
            for key in ("qualification_valid_until", "grant_expires_at", "budget_deadline")
        )
    )
    _require(times["completed_at"] < times["valid_until"])
    _usage(value["usage"])
    execution = _object(
        value["execution"],
        "allocation process_generation gateway_designation gateway_boot gateway_load",
    )
    _require(all(item is None for item in execution.values()))
    return CapabilityRecord(_TOKEN, raw)


def decode_capability_material(raw: bytes) -> CapabilityRecord:
    value = _object(
        _read(raw, "model_capability_material"),
        "schema_version kind subject subject_digest observation observation_digest "
        "supported_settings cache_options blocking_codes",
    )
    subject = decode_capability_subject(canonical_json(value["subject"]))
    observation = decode_capability_observation(canonical_json(value["observation"]))
    observed = observation.record
    _require(subject.digest == value["subject_digest"] == observed["subject_digest"])
    _require(observation.digest == value["observation_digest"])
    case = observed["cases"][0]
    _require(case["case_id"] == subject.record["request"]["fixture_manifest_id"])
    _require(case["request_sha256"] == subject.record["request"]["request_sha256"])
    views = unavailable_views()
    _require(value["supported_settings"] == views["supported_settings"])
    _require(value["cache_options"] == views["cache_options"])
    _require(value["blocking_codes"] == list(BLOCKERS))
    return CapabilityRecord(_TOKEN, raw)


def _material(subject, observation):
    """Pure assembly only; its caller must establish original custody separately."""
    subject = decode_capability_subject(canonical_json(subject))
    observation = decode_capability_observation(canonical_json(observation))
    return decode_capability_material(
        canonical_json(
            {
                "schema_version": 1,
                "kind": "model_capability_material",
                "subject": subject.record,
                "subject_digest": subject.digest,
                "observation": observation.record,
                "observation_digest": observation.digest,
                **unavailable_views(),
                "blocking_codes": list(BLOCKERS),
            }
        )
    )
