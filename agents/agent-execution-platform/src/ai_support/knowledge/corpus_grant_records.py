"""Closed, inert corpus-grant wire records; parsing confers no authority."""

import re
from datetime import datetime

from ai_support.contracts import canonical_json, strict_json

MAX_BYTES = 65_536
MAX_COUNTER = 2**53 - 1
SCOPE_FIELDS = ("tenant_id", "application_project_id", "source_profile_id", "corpus_id")
PRINCIPAL_FIELDS = ("importer_principal_ids", "reader_principal_ids")

ERROR_CODES = frozenset(
    "corpus_grant_" + suffix
    for suffix in (
        "invalid_record",
        "record_too_large",
        "incomplete_pair",
        "scope_mismatch",
        "recovery_mismatch",
        "provenance_mismatch",
        "stored_state_mismatch",
        "operation_conflict",
        "cas_conflict",
        "counter_overflow",
        "sequence_conflict",
    )
)


class CorpusGrantError(ValueError):
    """A content-free failure from the fixed corpus-grant contract."""

    def __init__(self, code: str):
        if code not in ERROR_CODES:
            code = "corpus_grant_invalid_record"
        self.code = code
        super().__init__(code)


def _fail(suffix: str) -> None:
    raise CorpusGrantError("corpus_grant_" + suffix) from None


_COMMON = {"schema_version": "version", **dict.fromkeys(SCOPE_FIELDS, "text")}
_OPERATION = {"operation_id": "control", "command_sha256": "digest"}
_MEMBERS = dict.fromkeys(PRINCIPAL_FIELDS, "principals")
_COUNTERS = {"scope_denial_epoch": "positive", "recorded_seq": "positive"}
_RECOVERY = {"installation_recovery_generation": "text"}
_PROVENANCE = {
    "source_binding": "binding",
    "author_reference": "author",
    "recorded_at": "instant",
}
_BINDING = {
    "scope_sha256": "digest",
    "publication_id": "control",
    "configuration_generation": "positive",
    "import_sha256": "digest",
    "application_recovery_generation": "text",
}
_AUTHOR = {
    "actor_user_id": "text",
    "human_lease_id": "lease",
    "human_lease_sha256": "digest",
    "identity_provider_id": "text",
    "provider_revision": "natural",
    "principal_authorization_revision": "natural",
    "tenant_authorization_revision": "natural",
    "project_authorization_revision": "natural",
    "application_recovery_generation": "text",
    "admission_id": "control",
    "admission_sha256": "digest",
    "authorized_at": "instant",
    "expires_at": "instant",
}
_RECORDS = {
    "command": {
        **_COMMON,
        "operation_id": "control",
        "expected_revision": "natural",
        "expected_revision_sha256": "nullable_digest",
        "action": "action",
        **_MEMBERS,
    },
    "metadata": {
        **_COMMON,
        **_OPERATION,
        **_PROVENANCE,
        "recorded_seq": "positive",
        **_RECOVERY,
    },
    "revision": {
        **_COMMON,
        **_OPERATION,
        "revision": "positive",
        "predecessor_sha256": "nullable_digest",
        **_MEMBERS,
        "state": "state",
        **_PROVENANCE,
        **_COUNTERS,
        **_RECOVERY,
    },
    "head": {
        **_COMMON,
        "revision": "positive",
        "revision_sha256": "digest",
        "state": "state",
        **_COUNTERS,
        **_RECOVERY,
    },
    "receipt": {
        **_COMMON,
        **_OPERATION,
        "revision": "positive",
        "revision_sha256": "digest",
        **_COUNTERS,
        **_RECOVERY,
        "qualified_for_runtime": "false",
    },
}


def _envelope(content: bytes) -> None:
    if type(content) is not bytes or not content:
        _fail("invalid_record")
    if len(content) > MAX_BYTES:
        _fail("record_too_large")


def _closed(value, fields: dict[str, str]) -> None:
    if type(value) is not dict or value.keys() != fields.keys():
        _fail("invalid_record")
    for key, grammar in fields.items():
        _scalar(value[key], grammar)


def _scalar(value, grammar: str) -> None:
    valid = False
    if grammar == "text":
        valid = type(value) is str and 1 <= len(value) <= 512 and "\x00" not in value
        if valid:
            value.encode("utf-8", errors="strict")
    elif grammar in {"natural", "positive", "version"}:
        minimum = 0 if grammar == "natural" else 1
        maximum = 1 if grammar == "version" else MAX_COUNTER
        valid = type(value) is int and minimum <= value <= maximum
    elif grammar == "nullable_digest" and value is None:
        valid = True
    elif grammar in {"control", "digest", "nullable_digest", "lease"}:
        pattern = {
            "control": r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}",
            "digest": r"[0-9a-f]{64}",
            "nullable_digest": r"[0-9a-f]{64}",
            "lease": r"[0-9a-f]{32}",
        }[grammar]
        valid = type(value) is str and re.fullmatch(pattern, value) is not None
    elif grammar == "instant":
        valid = (
            type(value) is str
            and re.fullmatch(
                r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{6}Z", value
            )
            is not None
        )
        if valid:
            datetime(
                int(value[:4]),
                int(value[5:7]),
                int(value[8:10]),
                int(value[11:13]),
                int(value[14:16]),
                int(value[17:19]),
                int(value[20:26]),
            )
    elif grammar in {"action", "state"}:
        choices = ("replace", "deny") if grammar == "action" else ("enabled", "denied")
        valid = type(value) is str and value in choices
    elif grammar == "false":
        valid = value is False
    elif grammar == "principals":
        valid = type(value) is list and len(value) <= 64
        if valid:
            for principal in value:
                _scalar(principal, "text")
            valid = all(left < right for left, right in zip(value, value[1:], strict=False))
    elif grammar in {"binding", "author"}:
        _closed(value, _BINDING if grammar == "binding" else _AUTHOR)
        valid = True
    if not valid:
        _fail("invalid_record")


def _parse_record(content: bytes, kind: str) -> dict:
    """Validate structure only; cross-record provenance follows scope validation."""
    _envelope(content)
    try:
        value = strict_json(content, max_bytes=MAX_BYTES, max_nodes=1024)
        pending = [(value, 0)]
        while pending:
            item, depth = pending.pop()
            if depth > 8:
                _fail("invalid_record")
            if type(item) is dict:
                pending.extend((child, depth + 1) for child in item.values())
            elif type(item) is list:
                pending.extend((child, depth + 1) for child in item)
        if canonical_json(value) != content:
            _fail("invalid_record")
        _closed(value, _RECORDS[kind])
        if kind == "command":
            if (value["expected_revision"] == 0) != (value["expected_revision_sha256"] is None):
                _fail("invalid_record")
            denied = value["action"] == "deny"
        elif kind == "revision":
            if (value["revision"] == 1) != (value["predecessor_sha256"] is None):
                _fail("invalid_record")
            denied = value["state"] == "denied"
        else:
            denied = False
        if denied and any(value[key] for key in PRINCIPAL_FIELDS):
            _fail("invalid_record")
        return value
    except CorpusGrantError:
        raise
    except (ValueError, TypeError, UnicodeError, RecursionError):
        _fail("invalid_record")


def _encode_record(value: dict) -> bytes:
    content = canonical_json(value)
    _envelope(content)
    return content
