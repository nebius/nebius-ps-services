"""Operation identity grammar and wire idempotency-key derivation."""

from __future__ import annotations

import hashlib

import pytest

from nebius_vpngw.deploy.vm_ha_cloud import vm_ha_idempotency_key
from nebius_vpngw.nebius.identities import (
    ActionOperationId,
    CloudOperationId,
    CloudOperationIdError,
)


@pytest.mark.parametrize(
    "identifier",
    ["computeoperation-e00abc", "operations/provider-start", "op:1.2_3", "a" * 1024],
)
def test_opaque_operation_ids_written_by_earlier_releases_are_accepted(identifier) -> None:
    assert CloudOperationId(identifier) == identifier


@pytest.mark.parametrize("identifier", ["", " ", "op\nid", "op id", "\x00", "a" * 1025, None, 7])
def test_operation_ids_with_whitespace_or_control_content_are_rejected(identifier) -> None:
    with pytest.raises(CloudOperationIdError):
        CloudOperationId(identifier)


@pytest.mark.parametrize("action", ["phase retry", "phase:démarrer", "promotion-1:start:attempt-1"])
def test_any_action_id_maps_to_the_full_utf8_sha256_wire_key(action) -> None:
    assert ActionOperationId(action) == action
    assert vm_ha_idempotency_key(action) == hashlib.sha256(action.encode("utf-8")).hexdigest()


def test_valid_header_action_id_is_sent_unchanged() -> None:
    assert vm_ha_idempotency_key("owned-destroy-attempt") == "owned-destroy-attempt"
