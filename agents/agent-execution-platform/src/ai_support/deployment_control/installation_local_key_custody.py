"""Only the key invocation's HTTP and target observers; no borrowed witness cleanup."""

import asyncio

from ai_support.http_client_custody import AsyncClientOwner
from ai_support.local_operators.custody import LocalCustody

from .installation_journal_custody import _Resolver
from .installation_target import InstallationTargetCleanupPending


class LocalKeyOwners:
    def __init__(self):
        self.resolver = self.client = None
        self.target_owners = []

    def __repr__(self):
        return "<PrivateOriginalLocalKeyOwners>"

    def http(self, runtime, ca, request_gate):
        self.resolver = _Resolver(runtime, ca, request_gate)
        self.client = AsyncClientOwner(self.resolver._client, cleanup_seconds=5)
        return LocalCustody(self.resolver)

    def retain(self, error):
        pending, seen = [error], set()
        while pending:
            value = pending.pop()
            if value is None or id(value) in seen:
                continue
            seen.add(id(value))
            if isinstance(value, InstallationTargetCleanupPending) and all(
                value.owner is not owner for owner in self.target_owners
            ):
                self.target_owners.append(value.owner)
            pending.extend((value.__cause__, value.__context__))

    async def close(self):
        cancelled, clean = False, True
        if self.resolver is not None:
            self.resolver._closed = True
        owners = ([self.client] if self.client is not None else []) + self.target_owners
        for owner in owners:
            try:
                quiet = await owner.close()
            except asyncio.CancelledError:
                cancelled = True
                quiet = owner.quiet
            except BaseException:
                quiet = False
            clean = quiet is True and clean
        if cancelled and clean:
            raise asyncio.CancelledError
        return clean
