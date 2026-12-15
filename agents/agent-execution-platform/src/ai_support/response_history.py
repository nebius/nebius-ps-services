"""Join approved native history to committed continuation and input originals.

The trusted controller selects records in canonical progression order. A
projection digest describes the exact array emitted by its authorized native
renderer, which may include only a bounded view of a larger stored result.
Payloads and opaque reasoning are never logged or returned here.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from hashlib import sha256

from ai_support.contracts import canonical_json, strict_json
from ai_support.response_prefix import PrefixIdentity, ResponseSequence
from ai_support.task_context.inputs import MIB, binary, decode, public


@dataclass(frozen=True, slots=True, repr=False)
class ContinuationSource:
    """Current custody facts from the progression owner, independent of the request."""

    record: bytes
    verified_record_sha256: str
    producer_receipt_id: str
    payload_artifact_id: str
    payload: bytes
    input_manifest_artifact_id: str
    source_receipt_sha256: str
    projected_items_sha256: str


def _manifests(inputs: bytes, binding: bytes) -> dict[str, str]:
    # prepare_context has already verified and bounded every original.
    # Preserve the exact producing receipt, even for a shared input manifest.
    pending = [inputs]
    seen = set()
    matches = {}
    while pending:
        raw = pending.pop()
        key = sha256(raw).hexdigest()
        if key in seen:
            continue
        seen.add(key)
        row = decode(raw, 16 * MIB)
        if binary(row["binding_bytes"]) == binding:
            matches[key] = row["input_manifest_sha256"]
        for ref in row["inherited_receipts"]:
            pending.append(binary(ref["original_receipt_bytes"], 16 * MIB))
    return matches


def _projections(items: list[dict]) -> Iterator[tuple[str, bytes]]:
    # The prefix compiler already checked roles and paired each result with
    # its original call. A native model exchange is one response followed
    # by its tool results. User messages have their own authorization path.
    if all(item.get("role") == "user" for item in items):
        return
    if any(item.get("role") == "user" for item in items):
        raise ValueError
    split = next(
        (i for i, item in enumerate(items) if item.get("type") == "function_call_output"),
        len(items),
    )
    yield "model_response", canonical_json(items[:split])
    for item in items[split:]:
        if item.get("type") != "function_call_output":
            raise ValueError
        yield "tool_result", canonical_json([item])


def _record(
    source: ContinuationSource,
    kind: str,
    projection: bytes,
    binding: bytes,
    profile_digest: str,
    manifests: dict[str, str],
) -> dict:
    if (
        type(source) is not ContinuationSource
        or type(source.record) is not bytes
        or len(source.record) > MIB
        or type(source.verified_record_sha256) is not str
        or sha256(source.record).hexdigest() != source.verified_record_sha256
    ):
        raise ValueError
    row = public("ModelContinuationRecord", decode(source.record))
    if (
        row["kind"] != kind
        or canonical_json(row["binding"]) != binding
        or row["provider_profile_digest"] != profile_digest
        or type(source.producer_receipt_id) is not str
        or row["producer_receipt_id"] != source.producer_receipt_id
        or type(source.payload_artifact_id) is not str
        or row["payload_artifact_id"] != source.payload_artifact_id
        or type(source.input_manifest_artifact_id) is not str
        or row["input_manifest_artifact_id"] != source.input_manifest_artifact_id
        or type(source.source_receipt_sha256) is not str
        or manifests.get(source.source_receipt_sha256) != row["input_manifest_sha256"]
        or type(source.payload) is not bytes
        or row["payload_sha256"] != sha256(source.payload).hexdigest()
        or type(source.projected_items_sha256) is not str
        or source.projected_items_sha256 != sha256(projection).hexdigest()
    ):
        raise ValueError
    return row


def bind_history(
    *,
    sequence: ResponseSequence,
    prefix: PrefixIdentity,
    binding: bytes,
    inputs: bytes,
    profile_digest: str,
    selected: tuple[ContinuationSource, ...],
    limits: dict[str, int],
) -> PrefixIdentity:
    """Called after successful task projection and native sequence validation."""
    if type(selected) is not tuple or len(selected) > limits["closure_members"]:
        raise ValueError
    # Bound the complete retained input to this comparison before hashing
    # potentially large originals, even when the approved preview is tiny.
    remaining = limits["closure_metadata_bytes"]
    for item in selected:
        if (
            type(item) is not ContinuationSource
            or type(item.record) is not bytes
            or type(item.payload) is not bytes
        ):
            raise ValueError
        remaining -= len(item.record) + len(item.payload)
        if remaining < 0:
            raise ValueError
    manifests = _manifests(inputs, binding) if selected else {}
    pins = list(prefix.groups)
    offset = len(sequence.instructions) + len(sequence.references)
    records: set[str] = set()
    producers: set[tuple[str, str]] = set()
    artifacts: dict[str, str] = {}
    groups: set[str] = set()
    position = 0
    for index, group in enumerate(sequence.history + sequence.turn, offset):
        sources = []
        identity = None
        rows = strict_json(group.items, max_bytes=2 * MIB)
        for kind, projection in _projections(rows):
            if position >= len(selected):
                raise ValueError
            source = selected[position]
            position += 1
            row = _record(source, kind, projection, binding, profile_digest, manifests)
            producer = kind, source.producer_receipt_id
            if row["record_id"] in records or producer in producers:
                raise ValueError
            records.add(row["record_id"])
            producers.add(producer)
            for artifact, pin in (
                (source.payload_artifact_id, row["payload_sha256"]),
                (source.input_manifest_artifact_id, row["input_manifest_sha256"]),
            ):
                if artifacts.setdefault(artifact, pin) != pin:
                    raise ValueError
            if identity is None:
                identity = row["interaction_group_id"]
                if identity in groups:
                    raise ValueError
                groups.add(identity)
            elif row["interaction_group_id"] != identity:
                raise ValueError
            sources.append([source.verified_record_sha256, source.source_receipt_sha256])
        if sources:
            pins[index] = sha256(canonical_json([pins[index], sources])).hexdigest()
    if position != len(selected):
        raise ValueError
    return PrefixIdentity(prefix.settings_sha256, tuple(pins))
