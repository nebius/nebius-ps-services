"""Bounded support evidence from immutable observations.

The support worker emits provider documents for diagnosis. This adapter
renders them from an observation's exact source bytes, so the worker never
decodes or walks provider messages itself.
"""

from __future__ import annotations

import json

from .observations import Observed, source_message


def document(observed: Observed) -> str:
    """JSON text of the exact read behind ``observed``, as support exports it.

    ``observed`` must come from a read that retained its source. Allocation
    status details are narrowed to the address fields support uses.
    """
    from google.protobuf.json_format import MessageToDict  # type: ignore[import-untyped]

    message = source_message(observed)
    raw = MessageToDict(message, preserving_proto_field_name=True)
    if message.DESCRIPTOR.full_name == "nebius.vpc.v1.Allocation":
        status = raw.get("status", {})
        details = status.pop("details", {})
        status["allocation_details"] = {
            key: details[key]
            for key in ("allocated_cidr", "pool_id", "subnet_id")
            if key in details
        }
    return json.dumps(raw)
