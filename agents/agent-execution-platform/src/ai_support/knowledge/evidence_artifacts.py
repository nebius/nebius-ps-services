"""Private literal retrieval over an already registered immutable UTF-8 artifact.

The caller owns registration, current task membership and full source-lineage
authorization, destination policy, admission deadlines and the exact tokenizer. Nothing here
resolves caller-supplied names to files, URLs or storage objects.
"""

from __future__ import annotations

import base64
import codecs
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from hashlib import sha256

from ai_support._measured_page import measured_page
from ai_support.contracts import ContractRegistry, canonical_json, strict_json
from ai_support.security import seal, unseal

from .retrieval_fusion import Scope, _digest, _identifier, _integer, _utc

_SCAN = 1024 * 1024
_OUTPUT = 16 * 1024
_ORIGIN = datetime.min.replace(tzinfo=UTC)
_US = timedelta(microseconds=1)


class ArtifactUnavailable(ValueError):
    """A single diagnostic for missing, unauthorized or unusable evidence."""

    def __init__(self) -> None:
        super().__init__("artifact_unavailable")


def _require(ok: bool) -> None:
    if not ok:
        raise ArtifactUnavailable()


def _hash(value: object) -> str:
    return sha256(canonical_json(value)).hexdigest()


@dataclass(frozen=True, slots=True, repr=False)
class PinnedArtifact:
    """Verify once at trusted ingestion. Retain the same immutable bytes for all ranges."""

    metadata: bytes
    content: bytes
    cloud_workspace_id: str | None
    digest: str = field(init=False)

    def __post_init__(self) -> None:
        try:
            _require(type(self.metadata) is bytes and type(self.content) is bytes)
            if self.cloud_workspace_id is not None:
                _identifier(self.cloud_workspace_id)
            record = strict_json(self.metadata, max_bytes=_OUTPUT, max_nodes=16)
            ContractRegistry().validate("Artifact", record)
            _integer(record["bytes"], 0, 2**53 - 1)
            for key, value in record.items():
                if key != "bytes":
                    _identifier(value)
            actual = sha256(self.content).hexdigest()
            _require(record["bytes"] == len(self.content) and record["sha256"] == actual)
            decoder = codecs.getincrementaldecoder("utf-8")("strict")
            for offset in range(0, len(self.content), _SCAN):
                decoder.decode(self.content[offset : offset + _SCAN])
            decoder.decode(b"", final=True)
            object.__setattr__(self, "digest", actual)
        except (ValueError, TypeError, OverflowError, RecursionError):
            raise ArtifactUnavailable() from None


@dataclass(frozen=True, slots=True, repr=False)
class ArtifactAccess:
    """Trusted current reader facts, independent of both cursor and request."""

    scope: Scope
    principal_id: str
    task_id: str
    cloud_workspace_id: str | None
    scope_binding_id: str
    purpose: str
    output_audience_id: str
    destination_binding_sha256: str
    execution_epoch: int
    recovery_generation: str
    authorization_revision: int
    lineage_digest: str
    tokenizer_digest: str
    expires_at: datetime

    def binding(self, record: dict) -> str:
        _require(type(self.scope) is Scope)
        _require(
            record["tenant_id"] == self.scope.tenant_id
            and record["application_project_id"] == self.scope.application_project_id
        )
        if self.cloud_workspace_id is not None:
            _identifier(self.cloud_workspace_id)
        _digest(self.destination_binding_sha256)
        for identity in (
            self.principal_id,
            self.task_id,
            self.recovery_generation,
            self.scope_binding_id,
            self.purpose,
            self.output_audience_id,
        ):
            _identifier(identity)
        _integer(self.execution_epoch, 1)
        _integer(self.authorization_revision, 0)
        _digest(self.lineage_digest)
        _digest(self.tokenizer_digest)
        _utc(self.expires_at)
        return _hash(
            [
                record,
                self.principal_id,
                self.task_id,
                self.cloud_workspace_id,
                self.scope_binding_id,
                self.purpose,
                self.output_audience_id,
                self.destination_binding_sha256,
                self.execution_epoch,
                self.recovery_generation,
                self.authorization_revision,
                self.lineage_digest,
                self.tokenizer_digest,
            ]
        )


@dataclass(frozen=True, slots=True, repr=False)
class _Window:
    start: int
    issued: int
    expires: int
    matched: bool

    def encode(self, key: bytes, purpose: str, position: int, matched: bool = False) -> str:
        # Fixed-width fields fit the 128-character anchor even with authentication.
        value = f"{position:016x}{self.issued:016x}{self.expires:016x}{int(matched)}"
        return seal(key, purpose, value).rstrip("=")

    def open(self, key: bytes, purpose: str, token: str, size: int) -> _Window:
        _require(re.fullmatch("[A-Za-z0-9_-]{1,128}", token) is not None)
        padded = token + "=" * (-len(token) % 4)
        _require(base64.urlsafe_b64encode(base64.urlsafe_b64decode(padded)).decode() == padded)
        value = unseal(key, purpose, padded)
        _require(type(value) is str and re.fullmatch("[a-f0-9]{48}[01]", value) is not None)
        start, issued, expires = (int(value[k : k + 16], 16) for k in (0, 16, 32))
        _require(self.start <= start < size and issued <= self.issued < expires)
        return _Window(start, self.issued, min(expires, self.expires), value[-1] == "1")


def _search(
    chunk: bytes, query: str, limit: int, offset: int, size: int
) -> tuple[list[tuple[int, str]], int]:
    needle = query.encode()
    begin = 0
    items: list[tuple[int, str]] = []
    # Look one hit ahead, including overlaps. Keep a possible partial match
    # across the scan boundary. Read no preview bytes beyond this scan.
    while len(items) <= limit:
        found = chunk.find(needle, begin)
        if found == -1:
            break
        decoder = codecs.getincrementaldecoder("utf-8")("strict")
        preview = decoder.decode(chunk[found : found + len(needle) + 160])
        items.append((offset + found, preview))
        begin = found + 1
    end = offset + len(chunk)
    return items, size if end == size else end - len(needle) + 1


def read_artifact(
    raw: bytes,
    *,
    artifact: PinnedArtifact,
    access: ArtifactAccess,
    secret: bytes,
    source_authorized: Callable[[ArtifactAccess, bytes], bool],
    destination_authorized: Callable[[ArtifactAccess, bytes], bool],
    clock: Callable[[], datetime],
    deadline: datetime,
    measure: Callable[[bytes], int],
) -> bytes:
    """Render one exact response. Denial and failure never return a preview or handle."""
    try:
        _require(type(access) is ArtifactAccess and type(artifact) is PinnedArtifact)
        _require(type(secret) is bytes and len(secret) == 32 and type(raw) is bytes)
        hard_stop = time.monotonic() + 3
        started = last = clock()
        _utc(started)
        _utc(deadline)
        record = strict_json(artifact.metadata, max_bytes=_OUTPUT, max_nodes=16)
        binding = access.binding(record)
        _require(artifact.cloud_workspace_id == access.cloud_workspace_id)
        metadata = canonical_json(record)
        window = _Window(
            0,
            (started - _ORIGIN) // _US,
            (min(access.expires_at, deadline) - _ORIGIN) // _US,
            False,
        )

        def check() -> None:
            nonlocal last
            now = clock()
            _utc(now)
            _require(time.monotonic() < hard_stop)
            _require(last <= now < deadline and now - started < timedelta(seconds=3))
            _require((now - _ORIGIN) // _US < window.expires)
            last = now

        def authorize() -> None:
            # Both owners see only current access facts and canonical reference metadata.
            check()
            for policy in (source_authorized, destination_authorized):
                try:
                    allowed = policy(access, metadata)
                except Exception:
                    # Authority adapters may carry private diagnostics on failure.
                    raise ArtifactUnavailable() from None
                _require(allowed is True)
                check()

        check()
        registry = ContractRegistry()
        selector = strict_json(raw, max_bytes=_OUTPUT, max_nodes=12)
        _require(type(selector) is dict)
        search = "query" in selector
        registry.validate(
            "EvidenceArtifactSearchRequest" if search else "EvidenceArtifactExcerptRequest",
            selector,
        )
        _require(
            selector["artifact_id"] == record["artifact_id"]
            and selector["object_version"] == record["object_version"]
            and selector["sha256"] == record["sha256"] == artifact.digest
        )
        limit = selector["limit" if search else "max_chars"]
        _integer(limit, 1, 20 if search else 8192)
        cursor = selector.pop("cursor")
        continuation = "evidence-page-v1:" + _hash([binding, selector])
        anchor = "evidence-anchor-v1:" + binding
        size = len(artifact.content)
        if not search:
            window = window.open(secret, anchor, selector["anchor_id"], size)
        if cursor is not None:
            window = window.open(secret, continuation, cursor, size)
        authorize()
        offset = window.start
        chunk = artifact.content[offset : offset + (_SCAN if search else 4 * limit)]
        end = offset + len(chunk)
        excerpt = ""
        if search:
            items, following = _search(chunk, selector["query"], limit, offset, size)
        else:
            decoder = codecs.getincrementaldecoder("utf-8")("strict")
            excerpt = decoder.decode(chunk, final=end == size)[:limit]
            _require(bool(excerpt))
            items = [(offset, excerpt)]
            following = offset + len(excerpt.encode())
        check()
        elapsed = (last - started) // timedelta(milliseconds=1)
        count = min(limit, len(items))
        while True:
            after = items[count][0] if count < len(items) else following
            complete = after == size
            matched = window.matched or count > 0
            outcome = ("ok" if matched else "no_match") if complete else "partial"
            reason = "page_limit"
            if search and count == len(items):
                reason = "scan_limit"
            elif count < min(limit, len(items)) or (not search and len(excerpt) < limit):
                reason = "output_limit"
            page = {
                "outcome": outcome,
                "artifact": record,
                "scope_digest": binding,
                "items": [
                    {"anchor_id": window.encode(secret, anchor, position), "text": text}
                    for position, text in items[:count]
                ],
                "complete": complete,
                "omissions": [] if complete else [reason],
                "next_cursor": None
                if complete
                else window.encode(secret, continuation, after, matched),
                "scanned_bytes": len(chunk),
                "scan_elapsed_ms": elapsed,
                "tokenizer_digest": access.tokenizer_digest,
            }
            result = measured_page(page, measure, check, profile="artifact")
            if result is not None:
                registry.validate("EvidenceArtifactResponse", page)
                authorize()
                return result
            if search:
                _require(count > 1)
                count -= 1
            else:
                _require(len(excerpt) > 1)
                excerpt = excerpt[: len(excerpt) // 2]
                items[0] = (offset, excerpt)
                following = offset + len(excerpt.encode())
    except (ValueError, TypeError, OverflowError, RecursionError, OSError, KeyError):
        raise ArtifactUnavailable() from None
