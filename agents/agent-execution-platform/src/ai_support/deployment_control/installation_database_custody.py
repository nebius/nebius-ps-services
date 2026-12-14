"""Compose original journal and actual SQL child cleanup without dropping custody."""

import asyncio

from .installation_journal_custody import _Owners


class InstallationDatabaseCleanupPending(RuntimeError):
    def __init__(self, owner):
        super().__init__("installation_database_cleanup_unconfirmed")
        self.owner = owner


class _DatabaseOwners(_Owners):
    def __init__(self, witness):
        super().__init__(witness)
        self.sql = None
        self.schema = None
        self._sql_close = None
        self._schema_close = None

    def __repr__(self):
        return "<PrivateInstallationDatabaseOwners>"

    def retain(self, error):
        super().retain(error)
        pending, seen = [error], set()
        while pending:
            value = pending.pop()
            if value is None or id(value) in seen:
                continue
            seen.add(id(value))
            if isinstance(value, InstallationDatabaseCleanupPending):
                self.failures.append(value)
                if value.owner is not self and all(
                    value.owner is not owner for owner in self.target_owners
                ):
                    self.target_owners.append(value.owner)
            pending.extend((value.__cause__, value.__context__))

    async def close(self):
        clean, cancelled = True, False
        if self.sql is not None:
            clean, cancelled = await self._close_thread("_sql_close", self.sql.close)
        if self.schema is not None:
            quiet, interrupted = await self._close_thread("_schema_close", self.schema.close)
            clean, cancelled = quiet and clean, interrupted or cancelled
        try:
            clean = await super().close() and clean
        except asyncio.CancelledError:
            # The inherited owner raises cancellation only after every child is quiet.
            cancelled = True
        if cancelled and clean:
            raise asyncio.CancelledError
        return clean
