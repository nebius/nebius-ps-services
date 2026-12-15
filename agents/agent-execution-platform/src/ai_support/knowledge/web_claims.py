"""Review exact original-page claim anchors against current Knowledge lineage.

The Knowledge owner supplies the complete immutable review set and authenticates
its provenance, assessments, timestamps and the current request's closure pin.
Byte agreement alone cannot verify a claim or authorize serving evidence.
"""

from __future__ import annotations

import hashlib
from dataclasses import asdict, dataclass, field
from typing import Any

from ai_support.contracts import ContractRegistry, canonical_json, strict_json
from ai_support.knowledge.lineage_closure import (
    Context,
    EvidenceRef,
    ExternalCheck,
    LineageNode,
    _digest,
    _private_ref,
    _validate_lineage_closure,
)
from ai_support.public_web_admission import _timestamp
from ai_support.public_web_direct import assess_direct_read
from ai_support.public_web_research import _text
from ai_support.public_web_results import WebSource


@dataclass(frozen=True, slots=True, kw_only=True, repr=False)
class ExtractAnchor:
    """An independently assessed half-open UTF-8 byte range on a retained page."""

    ref: EvidenceRef
    url: str
    claim_sha256: str
    request_sha256: str
    retrieved_at: str
    fresh_until: str
    product: str
    version: str
    authority: str
    transformations: tuple[str, ...]
    start: int
    end: int
    excerpt_sha256: str
    assessment: bytes


@dataclass(frozen=True, slots=True)
class ClaimReview:
    status: str
    partial: bool
    source_statuses: tuple[str, ...]
    anchors: tuple[ExtractAnchor, ...] = field(repr=False)
    stale: tuple[int, ...]
    inapplicable: tuple[int, ...]
    digest: str = field(repr=False)
    qualified_for_runtime: bool = field(default=False, init=False)


def _check_anchor(
    anchor: ExtractAnchor, source: WebSource, registry: ContractRegistry
) -> dict[str, Any]:
    if (
        source.status != "retrieved"
        or source.content is None
        or anchor.ref.content_digest != source.sha256
        or type(anchor.start) is not int
        or type(anchor.end) is not int
        or type(anchor.transformations) is not tuple
        or len(anchor.transformations) > 100
        or type(anchor.assessment) is not bytes
    ):
        raise ValueError
    for value in (anchor.product, anchor.version, *anchor.transformations):
        _text(value)
    _digest(anchor.excerpt_sha256)
    raw = source.content.encode("utf-8")
    if not 0 <= anchor.start < anchor.end <= len(raw):
        raise ValueError
    excerpt = raw[anchor.start : anchor.end]
    if (
        not excerpt.decode("utf-8").strip()
        or hashlib.sha256(excerpt).hexdigest() != anchor.excerpt_sha256
    ):
        raise ValueError
    assessment = strict_json(anchor.assessment, max_bytes=2048)
    registry.validate("ClaimAssessment", assessment)
    if assessment["method"] != "documented" or assessment["lifecycle_status"] != "eligible":
        raise ValueError
    return {
        **asdict(anchor),
        "assessment": assessment,
        "ref": _private_ref(anchor.ref),
        "transformations": list(anchor.transformations),
    }


def review_extract_claim(
    *,
    read: dict[str, Any],
    anchors: tuple[ExtractAnchor, ...],
    claim_sha256: str,
    product: str,
    version: str,
    context: Context,
    nodes: tuple[LineageNode, ...],
    external_checks: tuple[ExternalCheck, ...],
    schema_bytes: bytes,
    closure_sha256: str,
) -> ClaimReview:
    """Review one claim at result admission. Never retrieve, publish or promote it."""
    try:
        _digest(claim_sha256)
        _digest(closure_sha256)
        _text(product)
        _text(version)
        if (
            type(read) is not dict
            or type(context) is not Context
            or context.domain != "knowledge"
            or type(anchors) is not tuple
            or not 1 <= len(anchors) <= 100
            or any(
                type(anchor) is not ExtractAnchor
                or type(anchor.ref) is not EvidenceRef
                or anchor.ref.domain != "knowledge"
                for anchor in anchors
            )
        ):
            raise ValueError
        closure = _validate_lineage_closure(
            tuple(anchor.ref for anchor in anchors),
            nodes,
            external_checks,
            context,
            schema_bytes=schema_bytes,
        )
        if closure.code != "complete" or closure.digest != closure_sha256:
            raise ValueError
        batch = assess_direct_read(**read)
        scope = read["need"].scope
        if (
            batch.tool != "extract"
            or scope.tenant_id != context.scope.tenant_id
            or scope.application_project_id != context.scope.application_project_id
        ):
            raise ValueError
        admission = read["admission"]
        now = _timestamp(admission["now"])
        mode = admission["integration"]["public_web_policy"]["source_mode"]
        sources = {source.url: source for source in batch.sources}
        registry = ContractRegistry()
        seen = set()
        provenance: dict[str, tuple[EvidenceRef, str, str, tuple[str, ...]]] = {}
        originals: dict[EvidenceRef, str] = {}
        reports = []
        stale = []
        inapplicable = []
        current = set()
        for index, anchor in enumerate(anchors):
            _text(anchor.url, 2048)
            _digest(anchor.request_sha256)
            _digest(anchor.claim_sha256)
            if (
                anchor.claim_sha256 != claim_sha256
                or anchor.request_sha256 != read["response_to"]
                or type(anchor.authority) is not str
                or anchor.authority != mode
                or _timestamp(anchor.retrieved_at) > now
                or _timestamp(anchor.retrieved_at) >= _timestamp(anchor.fresh_until)
            ):
                raise ValueError
            report = _check_anchor(anchor, sources[anchor.url], registry)
            key = (anchor.url, anchor.start, anchor.end)
            page = (anchor.ref, anchor.retrieved_at, anchor.fresh_until, anchor.transformations)
            if (
                key in seen
                or provenance.setdefault(anchor.url, page) != page
                or originals.setdefault(anchor.ref, anchor.url) != anchor.url
            ):
                raise ValueError
            seen.add(key)
            reports.append(report)
            expired = now >= _timestamp(anchor.fresh_until)
            mismatch = (anchor.product, anchor.version) != (product, version)
            if expired:
                stale.append(index)
            if mismatch:
                inapplicable.append(index)
            if not expired and not mismatch:
                current.add(report["assessment"]["verification_status"])
        if "verified" in current:
            status = "conflict" if "refuted" in current else "supported"
        else:
            status = "refuted" if "refuted" in current else "unverified"

        receipt = canonical_json(
            {
                "claim": claim_sha256,
                "product": product,
                "version": version,
                "closure": closure_sha256,
                "checked_at": admission["now"],
                "anchors": reports,
                "status": status,
                "output": hashlib.sha256(read["output"]).hexdigest(),
                "truncated": read["truncated"],
            }
        )
        return ClaimReview(
            status,
            batch.status == "partial" or len(provenance) != len(sources),
            tuple(s.status for s in batch.sources),
            anchors,
            tuple(stale),
            tuple(inapplicable),
            hashlib.sha256(receipt).hexdigest(),
        )
    except (KeyError, TypeError, ValueError, RecursionError, OverflowError):
        raise ValueError("Invalid Extract evidence") from None
