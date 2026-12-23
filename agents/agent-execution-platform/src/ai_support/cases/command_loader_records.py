"""Closed command-loader request and canonical reference-only response."""

from __future__ import annotations

import re
from datetime import datetime

from ai_support.contracts import canonical_json, strict_json

from .message_application_records import MAX_INTEGER, MessageApplicationError, _text

MAX_REQUEST = 4096
MAX_RESPONSE = 65536
SQL = "SELECT aep.load_case_commands(%s,%s,%s,%s,%s)"
REQUEST_FIELDS = {"schema_version", "workflow_binding_id", "after_sequence", "limit"}
TEXT_FIELDS = {
    "deployment_id",
    "environment_id",
    "tenant_id",
    "application_project_id",
    "case_id",
    "workflow_binding_id",
    "temporal_namespace",
    "workflow_id",
    "worker_deployment_name",
    "worker_build_id",
    "recovery_generation",
}
DIGEST_FIELDS = {"release_manifest_digest", "configuration_digest"}
RESPONSE_FIELDS = (
    TEXT_FIELDS
    | DIGEST_FIELDS
    | {
        "schema_version",
        "generation",
        "after_sequence",
        "through_sequence",
        "high_watermark",
        "has_more",
        "commands",
    }
)
COMMAND_FIELDS = {
    "command_id",
    "sequence",
    "kind",
    "payload_digest",
    "expected_objective_revision",
    "deadline",
}


class CommandLoaderError(MessageApplicationError):
    """Status-only refusal; never expose SQL diagnostics or source records."""


def _integer(value, minimum=0, maximum=MAX_INTEGER):
    return type(value) is int and minimum <= value <= maximum


def _digest(value):
    return type(value) is str and re.fullmatch("[a-f0-9]{64}", value) is not None


def decode_request(raw):
    if type(raw) is not bytes or not raw:
        raise CommandLoaderError(400)
    if len(raw) > MAX_REQUEST:
        raise CommandLoaderError(413)
    try:
        value = strict_json(raw, max_bytes=MAX_REQUEST, max_nodes=16)
    except (ValueError, TypeError, RecursionError):
        raise CommandLoaderError(400) from None
    if not (
        type(value) is dict
        and set(value) == REQUEST_FIELDS
        and type(value["schema_version"]) is int
        and value["schema_version"] == 1
        and _text(value["workflow_binding_id"])
        and _integer(value["after_sequence"])
        and _integer(value["limit"], 1, 100)
    ):
        raise CommandLoaderError(422)
    return value


def decode_response(raw, request, case_id):
    """Validate the complete bounded SQL result before any response is disclosed."""
    try:
        value = strict_json(raw, max_bytes=MAX_RESPONSE, max_nodes=2048)
        if not (
            type(value) is dict
            and set(value) == RESPONSE_FIELDS
            and canonical_json(value) == raw
            and all(_text(value[key]) for key in TEXT_FIELDS)
            and all(_digest(value[key]) for key in DIGEST_FIELDS)
            and type(value["schema_version"]) is int
            and value["schema_version"] == 1
            and type(value["generation"]) is int
            and value["generation"] == 1
            and value["case_id"] == case_id
            and value["workflow_binding_id"] == request["workflow_binding_id"]
            and all(
                _integer(value[key])
                for key in ("after_sequence", "through_sequence", "high_watermark")
            )
            and value["after_sequence"] == request["after_sequence"]
            and value["after_sequence"] <= value["through_sequence"] <= value["high_watermark"]
            and type(value["has_more"]) is bool
            and value["has_more"] == (value["through_sequence"] < value["high_watermark"])
            and type(value["commands"]) is list
            and len(value["commands"]) <= request["limit"]
            and value["through_sequence"] == value["after_sequence"] + len(value["commands"])
            and (value["commands"] or not value["has_more"])
        ):
            raise ValueError
        identities = set()
        for sequence, item in enumerate(value["commands"], value["after_sequence"] + 1):
            if not (
                type(item) is dict
                and set(item) == COMMAND_FIELDS
                and _text(item["command_id"])
                and item["command_id"] not in identities
                and _integer(item["sequence"], 1)
                and item["sequence"] == sequence
                and item["kind"] == ("create" if sequence == 1 else "message")
                and _digest(item["payload_digest"])
                and _integer(item["expected_objective_revision"], 1)
                and type(item["deadline"]) is str
                and re.fullmatch(
                    r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|\+00:00)", item["deadline"]
                )
            ):
                raise ValueError
            datetime.fromisoformat(item["deadline"].replace("Z", "+00:00"))
            identities.add(item["command_id"])
        return value
    except (ValueError, TypeError, KeyError, OverflowError, RecursionError):
        raise CommandLoaderError(500) from None
