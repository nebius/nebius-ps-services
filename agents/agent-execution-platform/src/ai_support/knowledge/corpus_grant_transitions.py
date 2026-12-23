"""Pure corpus-grant planning; originals and metadata are unauthenticated data."""

from dataclasses import dataclass, field
from hashlib import sha256

from ai_support.knowledge.corpus_grant_records import (
    MAX_COUNTER,
    PRINCIPAL_FIELDS,
    SCOPE_FIELDS,
    CorpusGrantError,
    _encode_record,
    _envelope,
    _fail,
    _parse_record,
)

__all__ = ["CorpusGrantError", "CorpusGrantPlan", "plan_corpus_grant"]


@dataclass(frozen=True, slots=True, repr=False)
class CorpusGrantPlan:
    receipt_bytes: bytes
    replay: bool
    new_revision_bytes: bytes | None
    new_head_bytes: bytes | None
    qualified_for_runtime: bool = field(default=False, init=False)

    def __repr__(self) -> str:
        return "CorpusGrantPlan(<redacted>)"


def _digest(content: bytes) -> str:
    return sha256(content).hexdigest()


def _join(summary: dict, revision: dict, content: bytes, *, receipt: bool) -> None:
    keys = ["revision", "scope_denial_epoch", "recorded_seq", "installation_recovery_generation"]
    keys += ["operation_id", "command_sha256"] if receipt else ["state"]
    if summary["revision_sha256"] != _digest(content) or any(
        summary[key] != revision[key] for key in keys
    ):
        _fail("stored_state_mismatch")


def plan_corpus_grant(
    command_bytes: bytes,
    *,
    current_head_bytes: bytes | None,
    current_revision_bytes: bytes | None,
    retained_operation_revision_bytes: bytes | None,
    retained_operation_receipt_bytes: bytes | None,
    producer_metadata_bytes: bytes,
) -> CorpusGrantPlan:
    """Produce bounded canonical bytes without performing or authorizing effects."""
    inputs = (
        ("command", command_bytes),
        ("metadata", producer_metadata_bytes),
        ("head", current_head_bytes),
        ("revision", current_revision_bytes),
        ("revision", retained_operation_revision_bytes),
        ("receipt", retained_operation_receipt_bytes),
    )
    # Every supplied envelope precedes every parse, including optional partial pairs.
    for index, (_, content) in enumerate(inputs):
        if index < 2 or content is not None:
            _envelope(content)
    command, metadata, head, current, retained, receipt = (
        _parse_record(content, kind) if content is not None else None for kind, content in inputs
    )
    if (head is None) != (current is None) or (retained is None) != (receipt is None):
        _fail("incomplete_pair")
    records = [
        record
        for record in (command, metadata, head, current, retained, receipt)
        if record is not None
    ]
    scope = {key: command[key] for key in SCOPE_FIELDS}
    if any(any(record[key] != value for key, value in scope.items()) for record in records):
        _fail("scope_mismatch")
    command_digest = _digest(command_bytes)
    if (
        metadata["operation_id"] != command["operation_id"]
        or metadata["command_sha256"] != command_digest
    ):
        _fail("provenance_mismatch")

    provenance = [record for record in (metadata, current, retained) if record is not None]
    installation = metadata["installation_recovery_generation"]
    application = metadata["source_binding"]["application_recovery_generation"]
    if any(
        record["installation_recovery_generation"] != installation for record in records[1:]
    ) or any(
        record[part]["application_recovery_generation"] != application
        for record in provenance
        for part in ("source_binding", "author_reference")
    ):
        _fail("recovery_mismatch")
    for record in provenance:
        author = record["author_reference"]
        if not author["authorized_at"] <= record["recorded_at"] < author["expires_at"]:
            _fail("provenance_mismatch")
    if current is not None:
        _join(head, current, current_revision_bytes, receipt=False)
    if retained is not None:
        _join(receipt, retained, retained_operation_revision_bytes, receipt=True)
        if current is None or retained["revision"] > current["revision"]:
            _fail("stored_state_mismatch")
        if retained["revision"] == current["revision"]:
            if retained_operation_revision_bytes != current_revision_bytes:
                _fail("stored_state_mismatch")
        elif not (
            retained["scope_denial_epoch"] < current["scope_denial_epoch"]
            and retained["recorded_seq"] < current["recorded_seq"]
            and retained["recorded_at"] <= current["recorded_at"]
        ):
            _fail("stored_state_mismatch")
        if (
            retained["revision"] + 1 == current["revision"]
            and _digest(retained_operation_revision_bytes) != current["predecessor_sha256"]
        ):
            _fail("stored_state_mismatch")
        if (
            retained["operation_id"] != command["operation_id"]
            or retained["command_sha256"] != command_digest
        ):
            _fail("operation_conflict")
        if (
            retained["revision"] != command["expected_revision"] + 1
            or retained["predecessor_sha256"] != command["expected_revision_sha256"]
            or retained["state"] != ("denied" if command["action"] == "deny" else "enabled")
            or any(retained[key] != command[key] for key in PRINCIPAL_FIELDS)
        ):
            _fail("stored_state_mismatch")
        if (
            metadata["author_reference"]["actor_user_id"]
            != retained["author_reference"]["actor_user_id"]
        ):
            _fail("provenance_mismatch")
        return CorpusGrantPlan(retained_operation_receipt_bytes, True, None, None)

    if command["expected_revision"] == 0:
        if current is not None:
            _fail("cas_conflict")
    elif (
        current is None
        or command["expected_revision"] != current["revision"]
        or command["expected_revision_sha256"] != _digest(current_revision_bytes)
    ):
        _fail("cas_conflict")
    previous_revision = current["revision"] if current is not None else 0
    previous_epoch = current["scope_denial_epoch"] if current is not None else 0
    if max(previous_revision, previous_epoch) == MAX_COUNTER:
        _fail("counter_overflow")
    if metadata["recorded_seq"] <= (current["recorded_seq"] if current is not None else 0):
        _fail("sequence_conflict")
    if current is not None and metadata["recorded_at"] < current["recorded_at"]:
        _fail("provenance_mismatch")

    revision = {
        **metadata,
        "revision": previous_revision + 1,
        "predecessor_sha256": command["expected_revision_sha256"],
        **{key: command[key] for key in PRINCIPAL_FIELDS},
        "state": "denied" if command["action"] == "deny" else "enabled",
        "scope_denial_epoch": previous_epoch + 1,
    }
    revision_bytes = _encode_record(revision)
    summary = {
        "schema_version": 1,
        **scope,
        "revision": revision["revision"],
        "revision_sha256": _digest(revision_bytes),
        "scope_denial_epoch": revision["scope_denial_epoch"],
        "recorded_seq": metadata["recorded_seq"],
        "installation_recovery_generation": installation,
    }
    head_bytes = _encode_record({**summary, "state": revision["state"]})
    receipt_bytes = _encode_record(
        {
            **summary,
            "operation_id": command["operation_id"],
            "command_sha256": command_digest,
            "qualified_for_runtime": False,
        }
    )
    return CorpusGrantPlan(receipt_bytes, False, revision_bytes, head_bytes)
