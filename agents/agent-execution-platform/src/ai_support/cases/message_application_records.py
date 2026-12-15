"""Closed message application records; these pure mechanics confer no authority."""

from __future__ import annotations

import hashlib
import re

from ai_support.contracts import canonical_json, strict_json

REQUEST_BYTES = 4096
MAX_INTEGER = 9007199254740991
REQUEST_FIELDS = frozenset(
    {
        "schema_version",
        "command_id",
        "workflow_binding_id",
        "transition_sequence",
        "decision_digest",
    }
)
SQL = "SELECT aep.commit_case_message(%s,%s,%s,%s,%s)"


class MessageApplicationError(Exception):
    def __init__(self, status):
        self.status = status
        super().__init__("Case message request unavailable")


def _text(value):
    return (
        type(value) is str
        and 1 <= len(value) <= 512
        and "\x00" not in value
        and not any(0xD800 <= ord(char) <= 0xDFFF for char in value)
    )


def decode_request(raw):
    if type(raw) is not bytes:
        raise MessageApplicationError(400)
    if len(raw) > REQUEST_BYTES:
        raise MessageApplicationError(413)
    try:
        value = strict_json(raw, max_bytes=REQUEST_BYTES, max_nodes=16)
    except (ValueError, TypeError, UnicodeError, RecursionError):
        raise MessageApplicationError(400) from None
    if (
        type(value) is not dict
        or set(value) != REQUEST_FIELDS
        or type(value["schema_version"]) is not int
        or value["schema_version"] != 1
        or type(value["transition_sequence"]) is not int
        or not 2 <= value["transition_sequence"] <= MAX_INTEGER
        or not _text(value["command_id"])
        or not _text(value["workflow_binding_id"])
        or type(value["decision_digest"]) is not str
        or re.fullmatch("[a-f0-9]{64}", value["decision_digest"]) is None
    ):
        raise MessageApplicationError(422)
    return value


def decision_digest(command, transition_sequence):
    """Digest an already authenticated original; never accept a supplied outcome."""
    value = {
        key: command[key]
        for key in (
            "tenant_id",
            "application_project_id",
            "case_id",
            "command_id",
            "workflow_binding_id",
            "generation",
            "expected_objective_revision",
        )
    }
    value.update(
        schema_version=1,
        operation="commit_case_message",
        input_digest=command["payload_digest"],
        transition_sequence=transition_sequence,
    )
    if (
        any(
            not _text(value[key])
            for key in (
                "tenant_id",
                "application_project_id",
                "case_id",
                "command_id",
                "workflow_binding_id",
            )
        )
        or type(value["generation"]) is not int
        or value["generation"] != 1
        or type(value["expected_objective_revision"]) is not int
        or not 1 <= value["expected_objective_revision"] <= MAX_INTEGER
        or type(transition_sequence) is not int
        or not 2 <= transition_sequence <= MAX_INTEGER
        or type(value["input_digest"]) is not str
        or re.fullmatch("[a-f0-9]{64}", value["input_digest"]) is None
    ):
        raise MessageApplicationError(422)
    return hashlib.sha256(canonical_json(value)).hexdigest()


def select_outcome(human, initial):
    """Independent specification oracle, never passed to the protected SQL writer."""
    if human == "expired":
        return "expired", "original_authority_expired"
    if human == "rejected":
        return "rejected", "original_authority_denied"
    if human != "applied":
        return None
    if initial in {"rejected", "expired"}:
        return initial, "initial_create_" + initial
    return ("applied", None) if initial == "applied" else None
