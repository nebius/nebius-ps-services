"""Fail-closed synchronous pagination for Nebius collection reads."""

from __future__ import annotations

import re
import typing as t
from collections.abc import Callable, Iterable
from dataclasses import dataclass

from .errors import FailureKind, NebiusError, NebiusReadUnavailable, failure_kind, ha_failure_kind

DEFAULT_MAX_PAGES = 1000
_SAFE_CONTEXT = re.compile(r"[A-Za-z][A-Za-z0-9 -]{0,63}\Z")


class NebiusPaginationError(NebiusError):
    """A complete Nebius collection could not be proven."""


@dataclass(frozen=True)
class EvidencePage:
    """One bounded diagnostic page and the continuation marker that proves more exist.

    ``document`` is the page as support JSON text, rendered in the adapter so
    no generated response leaves it. Operational lists never return this:
    they consume every page or fail.
    """

    document: str
    next_page_token: str

    @classmethod
    def of(cls, response: t.Any) -> EvidencePage:
        """Render one generated list response as the JSON text support exports."""
        import json

        from google.protobuf.json_format import MessageToDict  # type: ignore[import-untyped]

        token = getattr(response, "next_page_token", None)
        if not isinstance(token, str):
            raise NebiusPaginationError("Evidence page continuation is invalid")
        protobuf = getattr(response, "__pb2_message__", None)
        if protobuf is None:
            raise TypeError("Evidence page requires a generated Nebius list response")
        return cls(json.dumps(MessageToDict(protobuf, preserving_proto_field_name=True)), token)

    @property
    def truncated(self) -> bool:
        return bool(self.next_page_token)


def nebius_resource_id(resource: object) -> str | None:
    """Return a stable generated-resource ID when it is present."""

    metadata = getattr(resource, "metadata", None)
    value = getattr(metadata, "id", None)
    if isinstance(value, str) and value:
        return value
    value = getattr(resource, "id", None)
    return value if isinstance(value, str) and value else None


def _unavailable(context: str, error: Exception | None = None) -> t.NoReturn:
    message = f"{context} inventory is unavailable"
    if error is None:
        raise NebiusPaginationError(message)
    if isinstance(error, TimeoutError):
        # The runner's own deadline message is application-owned. An RPC timeout
        # has already been sanitized inside the attempt.
        failure = NebiusPaginationError(message, kind=context, action="list")
        failure.category = FailureKind.LOCAL_DEADLINE
        raise failure from error
    if isinstance(error, NebiusReadUnavailable) and error.__cause__ is not None:
        # Preserve the historical direct page cause, including its SDK status.
        raise NebiusPaginationError(
            message,
            cause=error.__cause__,
            service=error.service,
            kind=error.kind,
            action=error.action,
            resource_id=error.resource_id,
            attempts=error.attempts,
        ) from error.__cause__
    raise NebiusPaginationError(message, cause=error, kind=context, action="list") from error


def listing_failure(error: BaseException, *, ha_transport: bool = False) -> FailureKind:
    """Only page wrappers are transparent to inventory-specific decisions."""
    seen: set[int] = set()
    while isinstance(error, NebiusPaginationError) and error.__cause__ is not None:
        if error.attempts == 0:
            return FailureKind.UNKNOWN
        if id(error) in seen:
            break
        seen.add(id(error))
        error = error.__cause__
    return ha_failure_kind(error) if ha_transport else failure_kind(error)


def _wait(value: object) -> object:
    wait = getattr(value, "wait", None)
    return wait() if callable(wait) else value


def collect_nebius_pages(
    fetch_page: Callable[[str], object],
    *,
    context: str,
    items_field: str = "items",
    item_identity: Callable[[object], str | None] | None = None,
    max_pages: int = DEFAULT_MAX_PAGES,
) -> tuple[object, ...]:
    """Return one complete collection or fail without exposing partial items.

    ``fetch_page`` owns the provider request so every domain-specific parent,
    filter, page size, and retry option remains explicit at the call site.
    """

    if _SAFE_CONTEXT.fullmatch(context) is None:
        raise ValueError("pagination context must be a fixed safe label")
    if not isinstance(max_pages, int) or isinstance(max_pages, bool) or max_pages < 1:
        raise ValueError("max_pages must be a positive integer")
    if not isinstance(items_field, str) or not items_field:
        raise ValueError("items_field must be a non-empty string")

    buffered: list[object] = []
    page_token = ""
    seen_tokens = {page_token}
    seen_identities: set[str] = set()
    missing = object()

    for _page_number in range(max_pages):
        try:
            response = _wait(fetch_page(page_token))
        except (AssertionError, AttributeError, TypeError, NameError):
            raise
        except Exception as error:
            _unavailable(context, error)

        try:
            raw_items = getattr(response, items_field, missing)
            next_page_token = getattr(response, "next_page_token", missing)
        except Exception as error:
            _unavailable(context, error)
        if raw_items is missing or next_page_token is missing:
            _unavailable(context)
        try:
            if isinstance(raw_items, (str, bytes, bytearray, dict)) or not isinstance(
                raw_items, Iterable
            ):
                _unavailable(context)
            page_items = tuple(raw_items)
        except NebiusPaginationError:
            raise
        except Exception as error:
            _unavailable(context, error)

        if item_identity is not None:
            for item in page_items:
                try:
                    identity = item_identity(item)
                except Exception as error:
                    _unavailable(context, error)
                if identity is None:
                    continue
                if not isinstance(identity, str) or not identity:
                    _unavailable(context)
                if identity in seen_identities:
                    _unavailable(context)
                seen_identities.add(identity)

        if not isinstance(next_page_token, str):
            _unavailable(context)
        buffered.extend(page_items)
        if not next_page_token:
            return tuple(buffered)
        if next_page_token in seen_tokens:
            _unavailable(context)
        seen_tokens.add(next_page_token)
        page_token = next_page_token

    _unavailable(context)
