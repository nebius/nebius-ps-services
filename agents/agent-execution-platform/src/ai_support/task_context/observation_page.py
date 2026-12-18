"""Bound exact history pages over authorized, sanitized disposition records.

The owner controls scanning, current lineage checks, observation publication,
the local clock and the admitted tokenizer. No record here conveys authority.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

from ai_support._measured_page import measured_page
from ai_support.contracts import ContractRegistry, strict_json

from .inputs import MIB, digest, integer, require, text
from .observation_cursor import ObservationReader, ObservationWindow, _instant
from .records import WorkingStateError

_READERS = frozenset({"get_task_context", "list_task_observations", "get_case_history"})
_STOP = ("time_limit", "scan_limit", "unavailable")


@dataclass(frozen=True, slots=True, repr=False)
class ScannedObservation:
    """A committed position or end of a suppressed span. Count hidden bytes too."""

    through: int
    scanned_bytes: int
    view: bytes | None


def _view(raw: bytes, reader: ObservationReader, registry: ContractRegistry) -> dict:
    try:
        value = strict_json(raw, max_bytes=MIB, max_nodes=512)
        registry.validate("TaskObservationView", value)
    except (ValueError, TypeError, OverflowError, RecursionError):
        raise WorkingStateError("shape_rejected") from None
    for name in ("observation_id", "producer_receipt_id", "tool_name"):
        text(value[name])
    for reference in value["evidence"]:
        require(
            reference["tenant_id"] == reader.scope.tenant_id
            and reference["application_project_id"] == reader.scope.application_project_id,
            "authority_unavailable",
        )
        digest(reference["content_digest"])
        integer(reference["authorization_epoch"])
        integer(reference["recorded_from_seq"], 1)
    return value


def render_page(
    window: ObservationWindow,
    rows: tuple[ScannedObservation, ...],
    *,
    reader: ObservationReader,
    secret: bytes,
    stopped_by: str | None,
    clock: Callable[[], datetime],
    measure: Callable[[bytes], int],
) -> bytes:
    """Render a bounded scan batch, using only its longest fitting ordered prefix."""
    require(type(window) is ObservationWindow and type(reader) is ObservationReader)
    require(
        reader.binding() == window.binding and window.expires_at <= _instant(reader.expires_at),
        "authority_unavailable",
    )
    require(type(rows) is tuple and len(rows) <= MIB)
    require(stopped_by is None or type(stopped_by) is str and stopped_by in _STOP)
    last_sample = window.opened_at

    def check_time() -> datetime:
        nonlocal last_sample
        now = _instant(clock())
        require(
            last_sample <= now < window.expires_at
            and now - window.opened_at < timedelta(seconds=3),
            "bounded_profile_exceeded",
        )
        last_sample = now
        return now

    check_time()
    through = window.after
    scanned = 0
    for row in rows:
        require(type(row) is ScannedObservation)
        through = integer(row.through, through + 1, window.high_water)
        scanned += integer(row.scanned_bytes, 1, MIB - scanned)
        require(
            row.view is None or type(row.view) is bytes and 0 < len(row.view) <= row.scanned_bytes
        )
    require((through == window.high_water) == (stopped_by is None))
    registry = ContractRegistry()
    identities: set[str] = set()
    receipts: set[str] = set()
    items: list[dict] = []
    # positions[n] advances across suppressed spans after exactly n visible
    # records. If n+1 cannot fit it must be revisited on the next page.
    positions = [window.after]
    reason = stopped_by or "end_of_snapshot"
    for row in rows:
        if row.view is None:
            positions[-1] = row.through
            continue
        check_time()
        value = _view(row.view, reader, registry)
        if value["tool_name"] in _READERS:
            positions[-1] = row.through
            continue
        if len(items) == window.limit:
            reason = "page_limit"
            break
        require(
            value["observation_id"] not in identities
            and value["producer_receipt_id"] not in receipts
        )
        identities.add(value["observation_id"])
        receipts.add(value["producer_receipt_id"])
        items.append(value)
        positions.append(row.through)

    for length in range(len(items), -1, -1):
        position = positions[length]
        if position == window.after and position != window.high_water:
            break
        cursor = window.next_cursor(position, secret=secret, now=check_time())
        page = {
            "items": items[:length],
            "next_cursor": cursor,
            "coverage": "complete" if cursor is None else "partial",
            "reason": reason if length == len(items) else "output_limit",
        }
        try:
            raw = measured_page(page, measure, check_time, profile="history")
        except WorkingStateError:
            raise
        except ValueError:
            raise WorkingStateError("bounded_profile_exceeded") from None
        if raw is not None:
            return raw
    # Do not skip an oversized first item or issue a cursor that loops forever.
    raise WorkingStateError("bounded_profile_exceeded")
