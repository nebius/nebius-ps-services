"""Account for normalized public-web results without fetching or publishing sources.

The trusted adapter owns the response schema, dispatch binding, disclosure
checks and transport limits. Extract URLs are opaque identities from the approved batch.
Returned content is untrusted, even for a successful retrieval.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import Any, Literal

from ai_support._bounded_json import bounded_canonical_json
from ai_support.contracts import strict_json
from ai_support.public_web_admission import _direct_policy


@dataclass(frozen=True, slots=True)
class WebSource:
    url: str = field(repr=False)
    status: Literal["retrieved", "truncated", "failed", "missing", "lead"]
    position: int | None
    content: str | None = field(default=None, repr=False)

    @property
    def sha256(self) -> str | None:
        if self.content is None:
            return None
        return hashlib.sha256(self.content.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class WebBatch:
    tool: str
    status: Literal["retrieved", "partial", "failed", "leads", "empty"]
    truncated: bool
    sources: tuple[WebSource, ...]


def _policy(
    admission: dict[str, Any],
    tool: str,
    tool_id: str,
    policy_sha256: str,
    output: bytes,
    truncated: bool,
) -> dict[str, Any]:
    if type(output) is not bytes or type(truncated) is not bool:
        raise ValueError
    return _direct_policy(admission, tool, tool_id, policy_sha256)


def _page(row: dict[str, Any], index: int, *, snippet: bool = False) -> WebSource:
    text, cut = row["snippet" if snippet else "raw_content"], row["truncated"]
    if type(text) is not str or not text.strip() or type(cut) is not bool:
        raise ValueError
    if cut:
        return WebSource(row["url"], "truncated", index, text)
    return WebSource(row["url"], "lead" if snippet else "retrieved", index, text)


def _sources(data: Any, urls: list[str], truncated: bool) -> tuple[WebSource, ...]:
    if type(data) is not dict or data.keys() != {"results", "failed_results"}:
        raise ValueError
    remaining = set(urls)
    observed: dict[str, WebSource] = {}
    for name, fields in (
        ("results", {"url", "raw_content", "truncated"}),
        ("failed_results", {"url"}),
    ):
        rows = data[name]
        if type(rows) is not list or len(rows) > len(remaining):
            raise ValueError
        for index, row in enumerate(rows):
            if type(row) is not dict or row.keys() != fields:
                raise ValueError
            url = row["url"]
            if type(url) is not str or url not in remaining:
                raise ValueError
            remaining.remove(url)
            if name == "failed_results":
                observed[url] = WebSource(url, "failed", index)
                continue
            observed[url] = _page(row, index)
    if remaining and not truncated:
        raise ValueError
    for url in remaining:
        observed[url] = WebSource(url, "missing", None)
    return tuple(observed[url] for url in urls)


def assess_extract(
    *,
    admission: dict[str, Any],
    tool_id: str,
    policy_sha256: str,
    urls: list[str],
    output: bytes,
    truncated: bool,
) -> WebBatch:
    """Recheck eligibility and account for each requested URL in request order.

    Positions are zero-based within the corresponding success or failure list.
    A retrieved batch only describes transport coverage, never claim validity.
    """
    try:
        policy = _policy(admission, "extract", tool_id, policy_sha256, output, truncated)
        if (
            type(urls) is not list
            or not 1 <= len(urls) <= policy["extract"]["max_urls"]
            or any(
                type(url) is not str or len(url) > policy["max_input_bytes"] or not url.strip()
                for url in urls
            )
            or len(set(urls)) != len(urls)
        ):
            raise ValueError
        bounded_canonical_json(urls, limit=policy["max_input_bytes"], label="Extract batch")
        data = strict_json(output, max_bytes=policy["max_output_bytes"])
        sources = _sources(data, urls, truncated)
    except (KeyError, TypeError, ValueError, RecursionError, OverflowError):
        raise ValueError("Invalid extraction result") from None

    cut = truncated or any(source.status == "truncated" for source in sources)
    if not cut and all(source.status == "retrieved" for source in sources):
        return WebBatch("extract", "retrieved", False, sources)
    if not cut and all(source.status == "failed" for source in sources):
        return WebBatch("extract", "failed", False, sources)
    return WebBatch("extract", "partial", cut, sources)


def _ranked_sources(tool: str, data: Any, limit: int) -> tuple[WebSource, ...]:
    if type(data) is not dict or data.keys() != {"results"}:
        raise ValueError
    rows = data["results"]
    if type(rows) is not list or len(rows) > limit:
        raise ValueError
    key = {"map": None, "research": None, "search": "snippet", "crawl": "raw_content"}[tool]
    fields = {"url"} if key is None else {"url", key, "truncated"}
    seen: set[str] = set()
    sources = []
    for index, row in enumerate(rows):
        if type(row) is not dict or row.keys() != fields:
            raise ValueError
        url = row["url"]
        if type(url) is not str or not url.strip() or url in seen:
            raise ValueError
        seen.add(url)
        if key is None:
            sources.append(WebSource(url, "lead", index))
            continue
        sources.append(_page(row, index, snippet=tool == "search"))
    return tuple(sources)


def assess_discovery(
    *,
    admission: dict[str, Any],
    tool: Literal["search", "map", "crawl"],
    tool_id: str,
    policy_sha256: str,
    limit: int,
    output: bytes,
    truncated: bool,
) -> WebBatch:
    """Preserve provider order and distinguish unverified leads from page text."""
    try:
        if type(tool) is not str or tool not in ("search", "map", "crawl"):
            raise ValueError
        policy = _policy(admission, tool, tool_id, policy_sha256, output, truncated)
        maximum = policy[tool]["max_results" if tool == "search" else "max_pages"]
        if type(limit) is not int or not 1 <= limit <= maximum:
            raise ValueError
        data = strict_json(output, max_bytes=policy["max_output_bytes"])
        sources = _ranked_sources(tool, data, limit)
    except (KeyError, TypeError, ValueError, RecursionError, OverflowError):
        raise ValueError("Invalid discovery result") from None

    if truncated or any(source.status == "truncated" for source in sources):
        return WebBatch(tool, "partial", True, sources)
    if not sources:
        return WebBatch(tool, "empty", False, sources)
    return WebBatch(tool, "retrieved" if tool == "crawl" else "leads", False, sources)
