"""Closed detached invocation records. Parsing never establishes current authority."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from ai_support.agents.duty_assignments import reference
from ai_support.contracts import canonical_json, strict_json
from ai_support.runs.owner_records import _pack_bytes, _unpack_bytes

LIMIT = 65536
MAX_INTEGER = 2**53 - 1
HUMAN_FIELDS = {
    "principal_id",
    "session_hash",
    "identity_provider_id",
    "provider_revision",
    "principal_authorization_revision",
    "tenant_authorization_revision",
    "project_authorization_revision",
    "recovery_generation",
    "original_session_expires_at",
    "identity_validated_at",
}
ORIGINAL_FIELDS = {
    "schema_version",
    "kind",
    "invocation_id",
    "tenant_id",
    "application_project_id",
    "canonical_target",
    "request_bytes",
    "request_sha256",
    "root",
    "reviewer",
    "verifier",
    "assignment_id",
    "assignment_revision",
    "assignment_original_sha256",
    "policy_publication_id",
    "policy_original_sha256",
    "server_contract_identity_sha256",
    "human",
    "created_at",
    "expires_at",
    "original_sha256",
}
HEAD_FIELDS = {
    "schema_version",
    "tenant_id",
    "application_project_id",
    "invocation_id",
    "revision",
    "state",
    "original_sha256",
    "cancellation_generation",
    "result_version_id",
    "result_version_sha256",
    "updated_at",
}


class InvocationError(ValueError):
    """An invocation record or its current predecessor is unavailable."""


def require(condition):
    if not condition:
        raise InvocationError("Agent invocation unavailable")


def identifier(value):
    require(type(value) is str and 1 <= len(value) <= 512 and "\0" not in value)
    require(not any(0xD800 <= ord(char) <= 0xDFFF for char in value))
    return value


def integer(value, minimum=1):
    require(type(value) is int and minimum <= value <= MAX_INTEGER)
    return value


def digest(value):
    require(type(value) is str and re.fullmatch(r"[a-f0-9]{64}", value) is not None)
    return value


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def timestamp(value):
    require(
        type(value) is str
        and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{6}Z", value)
        is not None
    )
    try:
        result = datetime.fromisoformat(value)
    except ValueError:
        raise InvocationError("Agent invocation unavailable") from None
    require(result.tzinfo is UTC)
    return result


def time_text(value):
    require(type(value) is datetime and value.tzinfo is not None)
    return value.astimezone(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")


def closed(value, fields):
    require(type(value) is dict and all(type(key) is str for key in value) and set(value) == fields)


def command(value):
    closed(value, {"expected_revision", "candidate_digest"})
    integer(value["expected_revision"])
    digest(value["candidate_digest"])
    return value


def document(raw):
    require(type(raw) is bytes and 0 < len(raw) <= LIMIT)
    try:
        value = strict_json(raw, max_bytes=LIMIT, max_nodes=512)
        require(canonical_json(value) == raw)
    except (ValueError, TypeError, UnicodeError, RecursionError):
        raise InvocationError("Agent invocation unavailable") from None
    return value


def encode(value):
    pending = [(value, 0)]
    count = 0
    while pending:
        item, depth = pending.pop()
        count += 1
        require(depth <= 16 and count <= 512)
        if type(item) is dict:
            require(all(type(key) is str for key in item))
            pending.extend((child, depth + 1) for child in item.values())
        elif type(item) is str:
            require(len(item) <= LIMIT)
        elif type(item) is int:
            integer(item, 0)
        else:
            require(item is None)
    try:
        raw = canonical_json(value)
    except (ValueError, TypeError, UnicodeError):
        raise InvocationError("Agent invocation unavailable") from None
    require(len(raw) <= LIMIT)
    return raw


def human_reference(value):
    closed(value, HUMAN_FIELDS)
    for key in ("principal_id", "identity_provider_id", "recovery_generation"):
        identifier(value[key])
    digest(value["session_hash"])
    for key in (
        "provider_revision",
        "principal_authorization_revision",
        "tenant_authorization_revision",
        "project_authorization_revision",
    ):
        integer(value[key], 0)
    require(
        timestamp(value["identity_validated_at"]) < timestamp(value["original_session_expires_at"])
    )


@dataclass(frozen=True, slots=True, repr=False)
class AgentInvocationOriginal:
    canonical_bytes: bytes

    def __post_init__(self):
        value = document(self.canonical_bytes)
        closed(value, ORIGINAL_FIELDS)
        require(
            integer(value["schema_version"]) == 1 and value["kind"] == "agent_activation_invocation"
        )
        for key in (
            "invocation_id",
            "tenant_id",
            "application_project_id",
            "canonical_target",
            "assignment_id",
            "policy_publication_id",
        ):
            identifier(value[key])
        for key in (
            "request_sha256",
            "assignment_original_sha256",
            "policy_original_sha256",
            "server_contract_identity_sha256",
            "original_sha256",
        ):
            digest(value[key])
        integer(value["assignment_revision"])
        try:
            refs = [reference(value[key], author=True) for key in ("root", "reviewer", "verifier")]
            request = _unpack_bytes(value["request_bytes"], LIMIT)
        except (ValueError, TypeError, UnicodeError):
            raise InvocationError("Agent invocation unavailable") from None
        require(len({ref["agent_definition_id"] for ref in refs}) == 3)
        require(
            refs[0]["author_principal_id"]
            not in {refs[1]["author_principal_id"], refs[2]["author_principal_id"]}
        )
        require(value["canonical_target"] == refs[0]["agent_definition_id"])
        command_value = command(document(request))
        require(
            command_value
            == {
                "expected_revision": refs[0]["revision"],
                "candidate_digest": refs[0]["candidate_digest"],
            }
        )
        require(sha(request) == value["request_sha256"])
        human_reference(value["human"])
        created, expires = timestamp(value["created_at"]), timestamp(value["expires_at"])
        require(
            created
            < expires
            <= min(
                created + timedelta(seconds=120),
                timestamp(value["human"]["original_session_expires_at"]),
            )
        )
        require(timestamp(value["human"]["identity_validated_at"]) <= created)
        require(
            value["original_sha256"]
            == sha(
                canonical_json(
                    {key: item for key, item in value.items() if key != "original_sha256"}
                )
            )
        )

    @classmethod
    def create(cls, value):
        """Encode native request bytes using the existing bounded byte envelope."""
        closed(value, ORIGINAL_FIELDS - {"original_sha256"})
        require(type(value["request_bytes"]) is bytes and 0 < len(value["request_bytes"]) <= LIMIT)
        encoded = {**value, "request_bytes": _pack_bytes(value["request_bytes"])}
        encoded["original_sha256"] = sha(encode(encoded))
        return cls(encode(encoded))

    @property
    def record(self):
        return document(self.canonical_bytes)

    @property
    def request_bytes(self):
        return _unpack_bytes(self.record["request_bytes"], LIMIT)

    @property
    def receipt(self):
        value = self.record
        return {
            "schema_version": 1,
            "invocation_id": value["invocation_id"],
            "agent_definition_id": value["canonical_target"],
            "revision": value["root"]["revision"],
            "candidate_digest": value["root"]["candidate_digest"],
            "state": "pending",
            "expires_at": value["expires_at"],
        }


@dataclass(frozen=True, slots=True, repr=False)
class AgentInvocationHead:
    canonical_bytes: bytes

    def __post_init__(self):
        value = document(self.canonical_bytes)
        closed(value, HEAD_FIELDS)
        require(integer(value["schema_version"]) == 1)
        for key in ("tenant_id", "application_project_id", "invocation_id"):
            identifier(value[key])
        require(
            type(value["state"]) is str
            and value["state"] in {"pending", "applied", "rejected", "expired", "canceled"}
        )
        require(integer(value["revision"]) == (1 if value["state"] == "pending" else 2))
        integer(value["cancellation_generation"], 0)
        if value["state"] == "pending":
            require(value["cancellation_generation"] == 0)
        digest(value["original_sha256"])
        for key in ("result_version_id", "result_version_sha256"):
            if value["state"] == "applied":
                digest(value[key])
            else:
                require(value[key] is None)
        timestamp(value["updated_at"])

    @classmethod
    def from_mapping(cls, value):
        return cls(encode(value))

    @property
    def record(self):
        return document(self.canonical_bytes)

    @property
    def public(self):
        value = self.record
        return {
            key: value[key]
            for key in (
                "revision",
                "state",
                "cancellation_generation",
                "result_version_id",
                "result_version_sha256",
                "updated_at",
            )
        }
