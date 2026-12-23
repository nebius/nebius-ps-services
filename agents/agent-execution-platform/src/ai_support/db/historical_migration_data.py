"""Immutable non-Python input required by the historical Application sequence."""

import hashlib

HISTORICAL_PERMISSION_RESOURCE = "data/human-access.json"
HISTORICAL_PERMISSION_BYTES = 126719
HISTORICAL_PERMISSION_SHA256 = "6580c72d9f2f21135ea616b51a1c756153a0ec7b0e902c4c7c847d3baddc6954"


def verify_historical_permission_input(raw: bytes) -> None:
    """Reject altered or non-concrete input before historical DDL or acceptance."""
    if (
        type(raw) is not bytes
        or len(raw) != HISTORICAL_PERMISSION_BYTES
        or hashlib.sha256(raw).hexdigest() != HISTORICAL_PERMISSION_SHA256
    ):
        raise ValueError("historical_permission_input")
