"""Read-only, resource-scoped recovery of Compute creation receipts."""

from __future__ import annotations

from typing import Any

from ..nebius_pagination import collect_nebius_pages, nebius_resource_id
from .vm_ha_cloud import vm_ha_request_kwargs


def operations(service: Any, identifier: str) -> tuple[Any, ...]:
    """Collect all pages without logging the embedded private create requests."""
    from nebius.api.nebius.common.v1 import ListOperationsRequest

    if not isinstance(identifier, str) or not identifier:
        raise RuntimeError("Compute operation history requires a visible instance")
    result = collect_nebius_pages(
        lambda token: service.list(
            ListOperationsRequest(resource_id=identifier, page_size=100, page_token=token),
            **vm_ha_request_kwargs(),
        ),
        context="Compute operation history",
        items_field="operations",
        item_identity=nebius_resource_id,
    )
    raw = tuple(getattr(item, "__pb2_message__", item) for item in result)
    if any(getattr(item, "resource_id", None) != identifier for item in raw):
        raise RuntimeError("Compute operation history contains a different resource")
    return raw


def require_success(operation: Any) -> None:
    if not operation.id or not operation.HasField("status") or operation.status.code != 0:
        raise RuntimeError("Compute operation history lacks a successful receipt")


def confirm_accepted(service: Any, identifier: str, operation_id: str) -> None:
    records = [item for item in operations(service, identifier) if item.id == operation_id]
    if len(records) != 1:
        raise RuntimeError("Compute operation history cannot prove the accepted creation")
    require_success(records[0])
