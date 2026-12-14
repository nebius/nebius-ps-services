"""Participant in an authenticated owner's existing transaction, never an owner."""

from dataclasses import dataclass

from psycopg.pq import TransactionStatus
from psycopg.types.json import Jsonb

from ai_support.contracts import canonical_json, strict_json
from ai_support.domain_budgets.inputs import validated


@dataclass(frozen=True, slots=True, repr=False)
class ReservationReceipt:
    """Historical accounting only; provisional until the caller commits."""

    _raw: bytes

    def __repr__(self):
        return "ReservationReceipt(<private accounting; no runtime authority>)"

    def snapshot(self):
        return strict_json(self._raw, max_bytes=16384)


def reserve(connection, request):
    """Reserve a worst-case vector; do not commit, dispatch, settle or refund."""
    value = validated(request)
    if connection.info.transaction_status != TransactionStatus.INTRANS:
        raise ValueError("domain_budget_transaction_required")
    # The database repeats all invariant checks, including for direct SQL callers.
    # Scope settings filter rows; the future admission owner authenticates them.
    row = connection.execute("SELECT aep.budget_reserve(%s)", (Jsonb(value),)).fetchone()
    return ReservationReceipt(canonical_json(row[0]))
