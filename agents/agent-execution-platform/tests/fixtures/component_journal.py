"""Component journal algorithms only; never retained-original admission proof."""

from contextlib import contextmanager

import psycopg
from psycopg.rows import dict_row

from ai_support.deployment_control.registry import _bounds
from ai_support.local_operators.inputs import LocalOperatorError, require
from ai_support.local_operators.installation import lock_platform, read_platform
from ai_support.local_operators.journal import InstallationLocator, JournalBinding, LocalJournal
from ai_support.local_operators.journal_storage import deadline
from ai_support.local_operators.runtime_journal import LocalJournalObserver, LocalJournalPublisher
from ai_support.s3_io import _remaining


class _ComponentJournalIO:
    def begin_action(self):
        _remaining(self.end)

    def quiet(self):
        return not self._unsettled and not self.storage._children._unreaped

    async def fresh(self):
        # Component timing only; this fixture never claims original admission.
        _remaining(self.end)

    async def call(self, action, **data):
        with self._transaction(self.end) as connection:
            return self._algorithms().execute(connection, action, data, self._pin_record(self.pin))

    async def head(self):
        return self._head(self.storage, self.pin, self.expires)

    async def exact(self, reference):
        return self._exact(self.storage, reference, self.expires)

    async def current(self, key):
        return self.storage.get(key, self.expires)

    async def put(self, key, raw, **condition):
        return self.storage.put(key, raw, self.expires, **condition)

    async def read_entry(self, reference, sequence):
        return self._read_entry(self.storage, reference, sequence, self.expires)

    async def _observation(self, action, expires, *arguments):
        self.expires, self.end = expires, deadline(expires)
        async with self._storage(expires, self.end) as (self.storage, self.pin):
            service = LocalJournalObserver.__new__(LocalJournalObserver)
            service._owner, service.scope, service.binding = self, self.scope, self.binding
            return await getattr(service, action)(*arguments)

    async def reconcile_publication(self, operation_id, expires):
        return await self._observation("reconcile_publication", expires, operation_id)

    async def read_verified_entry(self, reference, sequence, expires):
        return await self._observation("read_verified_entry", expires, reference, sequence)


class ComponentMigrationJournal(_ComponentJournalIO, LocalJournal):
    """Migration fixture with shared observation algorithms and no original claim."""


class ComponentJournal(_ComponentJournalIO, LocalJournal):
    def __init__(self, scope, raw_profile, raw_binding, installation_file, custody, *, pool):
        self.scope, self.custody, self.pool = scope, custody, pool
        self.binding = JournalBinding.from_profile(raw_profile, scope, raw_binding)
        self.locator = InstallationLocator.from_file(
            installation_file, scope, self.binding, custody
        )
        self._unsettled = []

    @contextmanager
    def _transaction(self, end):
        try:
            with self.pool.connection(timeout=min(5, _remaining(end))) as connection:
                previous = connection.row_factory
                try:
                    connection.row_factory = dict_row
                    with connection.transaction():
                        _bounds(connection)
                        lock_platform(connection, self.scope.key())
                        anchor = read_platform(connection, self.scope.key(), generation_only=True)
                        require(
                            anchor is not None
                            and anchor["recovery_generation"] == self.scope.recovery_generation
                        )
                        yield connection
                        _remaining(end)
                finally:
                    connection.row_factory = previous
        except psycopg.Error:
            raise LocalOperatorError("Component journal transaction rejected") from None

    async def publish_next(self, expires):
        self.expires, self.end = expires, deadline(expires)
        async with self._storage(expires, self.end) as (self.storage, self.pin):
            # Deliberately bypass the exact production constructor in this fixture.
            service = LocalJournalPublisher.__new__(LocalJournalPublisher)
            service._owner, service.scope, service.binding = self, self.scope, self.binding
            return await service.publish_next()

    async def attach_journal(self, expires):
        raise LocalOperatorError("Component runtime cannot attach")

    async def freeze_published(self, *args):
        raise LocalOperatorError("Component runtime cannot freeze")
