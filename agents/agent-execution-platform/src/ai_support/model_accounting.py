"""Pure token accounting checks for the reservation owner. No ledger mutations."""

from __future__ import annotations

import re
from dataclasses import dataclass
from hashlib import sha256
from typing import get_args

from ai_support.contracts import ContractRegistry, canonical_json, strict_json
from ai_support.model_usage import check_model_usage
from ai_support.prompt_cache_types import CacheWriteUsageBillingClassValue, ModelUsage

_CONTRACTS = ContractRegistry()
_CLASSES = frozenset(get_args(CacheWriteUsageBillingClassValue))


@dataclass(frozen=True, slots=True)
class TokenRates:
    """Exact owner-pinned microunits per block. A write rate includes base input."""

    revision: str
    tokens_per_unit: int
    uncached: int
    read: int
    output: int
    writes: tuple[tuple[str, int], ...]


def _amount(value: int) -> int:
    if type(value) is not int or not 0 <= value < 2**53:
        raise ValueError("Invalid model accounting amount")
    return value


def _prices(rates: TokenRates) -> dict[str, int]:
    if (
        type(rates) is not TokenRates
        or type(rates.revision) is not str
        or not 1 <= len(rates.revision) <= 512
        or not _amount(rates.tokens_per_unit)
        or type(rates.writes) is not tuple
        or len(rates.writes) > len(_CLASSES)
    ):
        raise ValueError("Invalid token prices")
    for rate in (rates.uncached, rates.read, rates.output):
        _amount(rate)
    prices: dict[str, int] = {}
    for pair in rates.writes:
        if type(pair) is not tuple or len(pair) != 2:
            raise ValueError("Invalid write price")
        key, price = pair
        if type(key) is not str or key not in _CLASSES or key in prices:
            raise ValueError("Invalid write class")
        prices[key] = _amount(price)
    return prices


def reservation_cost(
    *,
    rates: TokenRates,
    input_tokens: int,
    output_limit: int,
    allowed_writes: tuple[str, ...],
) -> int:
    """Bound the whole context at the highest permitted rate, rounding up once."""
    prices = _prices(rates)
    if (
        type(allowed_writes) is not tuple
        or len(allowed_writes) > len(prices)
        or any(type(key) is not str or key not in prices for key in allowed_writes)
        or len(set(allowed_writes)) != len(allowed_writes)
    ):
        raise ValueError("Incomplete cache write prices")
    maximum = max(rates.uncached, rates.read, *(prices[key] for key in allowed_writes))
    numerator = _amount(input_tokens) * maximum + _amount(output_limit) * rates.output
    return _amount((numerator + rates.tokens_per_unit - 1) // rates.tokens_per_unit)


def _priced_cost(usage: ModelUsage, rates: TokenRates | None) -> int:
    if usage["billing_basis"] != "token" or usage["provider_receipt_ref"] is None:
        raise ValueError("Token settlement unavailable")
    billed = usage["billed_cost_microunits"]
    if billed is not None:
        return billed
    if rates is None or usage["availability"] != "complete":
        raise ValueError("Incomplete usage or pricing")
    prices = _prices(rates)
    uncached, read, output = (
        usage["uncached_input_tokens"],
        usage["cache_read_input_tokens"],
        usage["output_tokens"],
    )
    if (
        rates.revision != usage["pricing_revision"]
        or uncached is None
        or read is None
        or output is None
    ):
        raise ValueError("Missing counters or wrong price revision")
    numerator = uncached * rates.uncached + read * rates.read + output * rates.output
    for row in usage["cache_write_breakdown"]:
        key = row["billing_class"]
        if key not in prices:
            raise ValueError("Missing write class price")
        numerator += row["tokens"] * prices[key]
    whole, remainder = divmod(numerator, rates.tokens_per_unit)
    if remainder:
        # Only the billing owner can decide the rounding rule for an invoice.
        raise ValueError("Nonintegral cost requires authoritative evidence")
    return _amount(whole)


def check_receipt_cost(
    *,
    receipt: bytes,
    verified_sha256: str,
    request_id: str,
    reservation_id: str,
    model_binding: bytes | None,
    rates: TokenRates | None,
    no_charge_verified: bool,
) -> int | None:
    """Check a retained ModelReceipt against independent accounting-owner facts.

    The caller verifies the provider receipt, charge evidence and admission.
    None means the reservation stays held. A rejected receipt must be quarantined
    with the hold intact. No response status authorizes a refund or new call.
    """
    if (
        type(receipt) is not bytes
        or type(verified_sha256) is not str
        or sha256(receipt).hexdigest() != verified_sha256
        or type(request_id) is not str
        or type(reservation_id) is not str
        or type(no_charge_verified) is not bool
    ):
        raise ValueError("Invalid accounting evidence")
    record = strict_json(receipt)
    _CONTRACTS.validate("ModelReceipt", record)
    if (
        canonical_json(record) != receipt
        or record["request_id"] != request_id
        or record["reservation_id"] != reservation_id
    ):
        raise ValueError("Receipt identity mismatch")
    if record["execution_scope"] == "run":
        if (
            type(model_binding) is not bytes
            or canonical_json(record["model_binding"]) != model_binding
            or not re.fullmatch(r"[a-f0-9]{64}", record["model_binding"]["binding_digest"])
        ):
            raise ValueError("Run binding mismatch")
    elif model_binding is not None:
        raise ValueError("Unexpected Run binding")
    usage, _ = check_model_usage(record["usage"])
    state = record["reservation_state"]
    if state == "held":
        return None
    if state == "released_no_charge":
        if not no_charge_verified or usage["billed_cost_microunits"] not in (None, 0):
            raise ValueError("Missing or contradictory no-charge evidence")
        return 0
    if no_charge_verified:
        raise ValueError("Conflicting reservation disposition")
    return _priced_cost(usage, rates)
