"""Bounded private reservation input, independent of provider execution state."""

import re
from datetime import datetime

from ai_support.contracts import canonical_json

MAXIMUM = 2**53 - 1
AMOUNTS = ("tokens", "tool_calls", "model_calls", "cost_microunits")
KEYS = {
    "operation_id",
    "envelope_id",
    "expected_envelope_revision",
    "expected_fence",
    "request_id",
    "request_digest",
    "amounts",
    "deadline",
}
DEADLINE = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T([01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9](?:\.[0-9]{1,6})?Z"
)


def validated(value):
    """Return detached input; validity confers no authorization or currentness."""
    if type(value) is not dict or set(value) != KEYS:
        raise ValueError("domain_budget_request")
    for name in ("operation_id", "envelope_id", "request_id"):
        item = value[name]
        if type(item) is not str or not 1 <= len(item) <= 128 or "\x00" in item:
            raise ValueError("domain_budget_request")
    for name in ("expected_envelope_revision", "expected_fence"):
        if type(value[name]) is not int or not 1 <= value[name] <= MAXIMUM:
            raise ValueError("domain_budget_request")
    digest = value["request_digest"]
    if type(digest) is not str or re.fullmatch("[a-f0-9]{64}", digest) is None:
        raise ValueError("domain_budget_request")
    amounts = value["amounts"]
    if type(amounts) is not dict or set(amounts) != set(AMOUNTS):
        raise ValueError("domain_budget_request")
    if any(type(amounts[k]) is not int or not 0 <= amounts[k] <= MAXIMUM for k in AMOUNTS):
        raise ValueError("domain_budget_request")
    if not any(amounts.values()):
        raise ValueError("domain_budget_request")
    deadline = value["deadline"]
    if type(deadline) is not str or DEADLINE.fullmatch(deadline) is None:
        raise ValueError("domain_budget_request")
    try:
        datetime.fromisoformat(deadline.replace("Z", "+00:00"))
    except ValueError:
        raise ValueError("domain_budget_request") from None
    result = dict(value, amounts=dict(amounts))
    if len(canonical_json(result)) > 16384:
        raise ValueError("domain_budget_request")
    return result
