"""Doubles at the external Nebius SDK boundary for mutation submissions.

A mutation travels ``Cloud.mutate`` -> ``OperationServices.submit`` -> the
registered generated service. These helpers replace only that last step: the
mutation's own RPC, and optionally its service's operation ``Get``. Every other
service member still comes from the generated client the test already patched.
"""

from __future__ import annotations

from collections.abc import Callable
from types import SimpleNamespace
from typing import Any

from nebius_vpngw.nebius.mutations import Mutation


class _Service:
    def __init__(
        self,
        mutation: Mutation,
        original: Any,
        submit: Callable[..., Any],
        operation_get: Callable[..., Any] | None,
    ) -> None:
        self._mutation = mutation
        self._original = original
        self._submit = submit
        self._operation_get = operation_get

    def operation_service(self) -> Any:
        if self._operation_get is None:
            return self._original.operation_service()
        return SimpleNamespace(get=self._operation_get)

    def __getattr__(self, name: str) -> Any:
        if name == self._mutation.method:
            return self._submit
        return getattr(self._original, name)


def serve(
    monkeypatch: Any,
    submit: Callable[..., Any],
    *,
    operation_get: Callable[..., Any] | None = None,
) -> None:
    """Answer each mutation's own RPC with ``submit(request, **options)``.

    ``submit`` returns what the SDK returns: an operation response, or a request
    object whose ``wait()`` yields one. ``operation_get`` answers the owning
    service's operation ``Get`` the same way.
    """
    original = Mutation.service
    monkeypatch.setattr(
        Mutation,
        "service",
        lambda self, sdk: _Service(self, original(self, sdk), submit, operation_get),
    )
