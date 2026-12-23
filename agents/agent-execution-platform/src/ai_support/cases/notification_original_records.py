"""Bounded inert notification originals; authority stays with Cases.produce.

The captured audience lives in the immutable initial command input. This record
pins that input and its audience, without copying members or granting access.
No terminal outcome, expiry timestamp, inbox item or delivery is created here.
"""

from __future__ import annotations

import hashlib
import re

from ai_support.contracts import canonical_json, strict_json

LIMIT = 16 * 1024
MAX_INTEGER = 2**53 - 1
DESTINATION = {"destination_id": "case-local-inbox-v1", "kind": "case_local_inbox"}
POLICY = {
    "policy_id": "case-terminal-inbox-v1",
    "final_outcome_required": True,
    "coalescing": "none",
    "expiry_seconds": 24 * 60 * 60,
    "expiry_origin": "terminal_event_committed_at",
    "reasons": ["initial_create_rejected", "initial_create_expired"],
}
TEMPLATE = {
    "template_id": "case-unresolved-v1",
    "content": "Case {case_id} ended unresolved.",
}
KEYS = frozenset(
    [
        "schema_version",
        "kind",
        "tenant_id",
        "application_project_id",
        "case_id",
        "generation",
        "workflow_binding_id",
        "workflow_id",
        "initial_command_id",
        "initial_command_digest",
        "canonical_input_digest",
        "registration_id",
        "registration_revision",
        "registration_digest",
        "registration_observation_digest",
        "release_manifest_digest",
        "recovery_generation",
        "source_binding_id",
        "source_binding_revision",
        "source_binding_digest",
        "audience_command_id",
        "audience_path",
        "output_audience_id",
        "audience_revision",
        "audience_digest",
        "destination_id",
        "destination_digest",
        "policy_id",
        "policy_digest",
        "template_id",
        "template_digest",
    ]
)
_DIGESTS = frozenset(name for name in KEYS if name.endswith("_digest"))
_NUMBERS = frozenset(
    {
        "schema_version",
        "generation",
        "registration_revision",
        "source_binding_revision",
        "audience_revision",
    }
)
_NULLABLE = frozenset({"source_binding_id", "source_binding_revision", "source_binding_digest"})


def _require(condition):
    if not condition:
        raise ValueError("Case notification original rejected")


def digest(value):
    return hashlib.sha256(canonical_json(value)).hexdigest()


def fixed_fields():
    return {
        "schema_version": 1,
        "kind": "case_notification_original",
        "generation": 1,
        "audience_path": "source_context.audience",
        "destination_id": DESTINATION["destination_id"],
        "destination_digest": digest(DESTINATION),
        "policy_id": POLICY["policy_id"],
        "policy_digest": digest(POLICY),
        "template_id": TEMPLATE["template_id"],
        "template_digest": digest(TEMPLATE),
    }


def encode_original(value):
    """Validate closed observation data, never authenticate a caller or source."""
    _require(type(value) is dict and set(value) == KEYS)
    for key, item in value.items():
        if key in _NULLABLE and item is None:
            continue
        if key in _NUMBERS:
            _require(type(item) is int and 1 <= item <= MAX_INTEGER)
        elif key in _DIGESTS:
            _require(type(item) is str and re.fullmatch(r"[a-f0-9]{64}", item) is not None)
        else:
            _require(type(item) is str and 1 <= len(item) <= 512 and "\x00" not in item)
            try:
                item.encode("utf-8", "strict")
            except UnicodeError:
                _require(False)
    _require(all(value[key] == item for key, item in fixed_fields().items()))
    _require(value["audience_command_id"] == value["initial_command_id"])
    _require(len({value[key] is None for key in _NULLABLE}) == 1)
    raw = canonical_json(value)
    _require(0 < len(raw) <= LIMIT)
    return raw


def decode_original(raw):
    _require(type(raw) is bytes and 0 < len(raw) <= LIMIT)
    try:
        value = strict_json(raw, max_bytes=LIMIT)
        _require(encode_original(value) == raw)
        return value
    except (ValueError, TypeError, OverflowError, UnicodeError):
        raise ValueError("Case notification original rejected") from None


def original_record(command, payload, workflow, recovery):
    """Project only the actual accepted initial tuple; no request-selected policy."""
    try:
        _require(all(type(value) is dict for value in (command, payload, workflow)))
        registration = payload["registration"]
        context = payload["source_context"]
        audience = context["audience"]
        binding = context["source_binding"]
        _require(command["kind"] == "create" and command["run_id"] is None)
        _require(type(command["sequence"]) is int and command["sequence"] == 1)
        _require(type(command["generation"]) is int and command["generation"] == 1)
        _require(command["payload_ref"] == command["command_id"])
        _require(command["payload_digest"] == digest(payload))
        _require(payload["source_operation"] == "create_case")
        _require(
            command["principal_id"] == payload["actor_principal_id"] == context["principal_id"]
        )
        _require(command["case_id"] == payload["case_id"] == workflow["case_id"])
        _require(type(workflow["generation"]) is int and workflow["generation"] == 1)
        _require(workflow["run_id"] is None)
        _require(workflow["workflow_id"] == "case-" + command["case_id"] + "-1")
        _require(workflow["registration"] == registration)
        _require(
            workflow["registration_observation_digest"]
            == payload["registration_observation_digest"]
        )
        _require(workflow["release"] == registration["release_manifest_digest"])
        for key in ("tenant_id", "application_project_id"):
            _require(command[key] == registration[key] == context[key] == audience[key])
        _require(payload["request"]["application_project_id"] == command["application_project_id"])
        _require(recovery == context["recovery_generation"] == audience["recovery_generation"])
        _require(context["audience_digest"] == digest(audience))
        _require(command["audience_id"] == audience["output_audience_id"])
        source_id = source_revision = source_digest = None
        if binding is None:
            _require(payload["request"].get("source_binding_id") is None)
            _require(context["principal_grant"] is None and context["audience_grant"] is None)
            _require(audience["output_audience_id"] == registration["intake_audience_id"])
        else:
            source_id, source_revision = binding["source_binding_id"], binding["revision"]
            source_digest = digest(binding)
            _require(source_id == payload["request"]["source_binding_id"])
            _require(binding["output_audience_id"] == audience["output_audience_id"])
            _require(binding["recovery_generation"] == recovery)
            for key in ("tenant_id", "application_project_id"):
                _require(binding[key] == command[key])
            for key in ("principal_grant", "audience_grant"):
                _require(context[key]["source_binding_digest"] == source_digest)
        value = {
            **fixed_fields(),
            **{
                key: command[key]
                for key in ("tenant_id", "application_project_id", "case_id", "workflow_binding_id")
            },
            "workflow_id": workflow["workflow_id"],
            "initial_command_id": command["command_id"],
            "initial_command_digest": digest(command),
            "canonical_input_digest": command["payload_digest"],
            "registration_id": registration["registration_id"],
            "registration_revision": registration["revision"],
            "registration_digest": digest(registration),
            "registration_observation_digest": payload["registration_observation_digest"],
            "release_manifest_digest": registration["release_manifest_digest"],
            "recovery_generation": recovery,
            "source_binding_id": source_id,
            "source_binding_revision": source_revision,
            "source_binding_digest": source_digest,
            "audience_command_id": command["command_id"],
            "output_audience_id": audience["output_audience_id"],
            "audience_revision": audience["revision"],
            "audience_digest": context["audience_digest"],
        }
        encode_original(value)
        return value
    except (KeyError, TypeError, ValueError, OverflowError, UnicodeError):
        raise ValueError("Case notification original rejected") from None
