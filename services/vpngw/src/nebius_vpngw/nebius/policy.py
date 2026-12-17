"""Per-request policy for vpngw's Nebius API calls.

The caller owns the deadline: it decides how much time a call may take.
This module only supplies the per-request SDK options for that call.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, TypeVar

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
    For single-object reads a runner is also the error authority: "has a
    runner" means "raw errors". What it raises for a failed read reaches the
    caller unchanged, never wrapped in ``NebiusReadUnavailable``, which is why
    ``deploy.vm_ha_cloud.VM_HA_EXACT_READ`` is a pass-through runner: callers
    that classify raw SDK errors keep them. A list is different: each page runs
    through the paginator, which wraps whatever a page raises, a runner's error
    and ``TimeoutError`` included, as ``NebiusPaginationError`` with the original
    as ``__cause__``. (Design note for later stages: a caller that needs a
    list's raw errors needs its own paging, not a runner.)
    """

    request_kwargs: Callable[[], Mapping[str, Any]] = _no_request_kwargs
    runner: Callable[[Callable[[Mapping[str, Any]], Any]], Any] | None = None

    def __post_init__(self) -> None:
        if self.runner is not None and self.request_kwargs is not _no_request_kwargs:
            raise ValueError("a read policy takes request_kwargs or a runner, not both")

    def issue(self, call: Callable[[Mapping[str, Any]], T]) -> T:
        """Run one SDK request: ``runner(call)`` when set, else ``call(request_kwargs())``.

        Without a runner the call is made exactly once, with exactly the
        options ``request_kwargs`` returns: no retries, nothing added.
        """

        if self.runner is not None:
            result: T = self.runner(call)
            return result
        return call(self.request_kwargs())


WORKSTATION_READ = ReadPolicy()


# Workstation reads that already classify SDK failures keep the original exception.
WORKSTATION_EXACT_READ = ReadPolicy(runner=lambda call: call({}))
