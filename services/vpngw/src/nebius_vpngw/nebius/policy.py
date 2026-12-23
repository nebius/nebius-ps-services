"""Per-request policy for vpngw's Nebius API calls.

The caller owns the deadline: it decides how much time a call may take.
Each attempt applies the same error translation, independent of pacing.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, TypeVar

from .errors import NebiusReadUnavailable, is_sdk_error, is_transport_error, sanitize_cause

T = TypeVar("T")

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
    """How one read is issued: which SDK request options it carries, or who runs it.

    The caller owns any time budget (deadline). By default a policy only
    supplies per-request keyword options, e.g.
    ``deploy.vm_ha_cloud.vm_ha_request_kwargs`` for bounded reads, read again
    for every request. A caller that owns retries inside a deadline instead
    passes ``runner``: it receives the one SDK call (a function of the request
    options) and decides the options and attempts itself, e.g.
    ``lambda call: read_vm_ha_cloud(call, timeout_provider=...)``. A policy has
    one or the other, never both, so a runner never silently drops options.
    Every RPC attempt, including the wait, translates provider failures before
    the runner sees them. A runner owns timing and pacing only. It can still
    raise its own domain failure or deadline outside the call.
    """

    request_kwargs: Callable[[], Mapping[str, Any]] = _no_request_kwargs
    runner: Callable[[Callable[[Mapping[str, Any]], Any]], Any] | None = None

    def __post_init__(self) -> None:
        if self.runner is not None and self.request_kwargs is not _no_request_kwargs:
            raise ValueError("a read policy takes request_kwargs or a runner, not both")

    def issue(
        self,
        call: Callable[[Mapping[str, Any]], T],
        *,
        kind: str = "Resource",
        service: str | None = None,
        action: str = "get",
        resource_id: str | None = None,
    ) -> T:
        """Issue one call or hand it to the owner's runner. Never add retries."""
        attempts = 0

        def unavailable(error: Exception) -> NebiusReadUnavailable:
            return NebiusReadUnavailable(
                kind,
                cause=error,
                service=service,
                action=action,
                resource_id=resource_id,
                attempts=attempts,
            )

        def attempt(options: Mapping[str, Any]) -> T:
            nonlocal attempts
            attempts += 1
            try:
                return call(options)
            except TimeoutError as error:
                sanitize_cause(error)
                raise
            except Exception as error:
                if not is_transport_error(error):
                    raise
                raise unavailable(error) from error

        try:
            if self.runner is not None:
                result: T = self.runner(attempt)
                return result
            return attempt(self.request_kwargs())
        except Exception as error:
            # An SDK credential source may fail before the RPC starts. A
            # runner's own deadline or domain failure still belongs to it.
            if not is_sdk_error(error):
                raise
            raise unavailable(error) from error


WORKSTATION_READ = ReadPolicy()
WORKSTATION_EXACT_READ = ReadPolicy(runner=lambda call: call({}))
