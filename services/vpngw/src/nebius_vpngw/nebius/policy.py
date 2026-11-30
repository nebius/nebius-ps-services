"""Per-request policy for vpngw's Nebius API calls.

The caller owns the deadline: it decides how much time a call may take.
This module only supplies the per-request SDK options for that call.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

VM_HA_REQUEST_TIMEOUT_SECONDS = 30.0
VM_HA_PER_RETRY_TIMEOUT_SECONDS = 10.0
VM_HA_REQUEST_RETRIES = 3
VM_HA_OPERATION_TIMEOUT_SECONDS = 300.0
VM_HA_OPERATION_POLL_INTERVAL_SECONDS = 1.0

VM_HA_IDENTITY_AUTH_TIMEOUT_SECONDS = 15.0
VM_HA_IDENTITY_REQUEST_TIMEOUT_SECONDS = 10.0
VM_HA_IDENTITY_PER_RETRY_TIMEOUT_SECONDS = 5.0
VM_HA_IDENTITY_RETRIES = 1

CLI_TOKEN_BUDGET_SECONDS = 30.0


def _no_request_kwargs() -> Mapping[str, Any]:
    return {}


@dataclass(frozen=True)
class ReadPolicy:
    """How one read is issued: which SDK request options it carries.

    The caller owns any time budget (deadline); this only supplies per-request
    keyword options, e.g. deploy.vm_ha_cloud.vm_ha_request_kwargs for bounded reads.
    """

    request_kwargs: Callable[[], Mapping[str, Any]] = _no_request_kwargs


WORKSTATION_READ = ReadPolicy()
