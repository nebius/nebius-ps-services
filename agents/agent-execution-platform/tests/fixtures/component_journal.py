"""Component journal algorithms only; never retained-original admission proof."""

from contextlib import asynccontextmanager, contextmanager
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

from ai_support.contracts import canonical_json
from ai_support.db.binding import validate_binding, validate_connection
from ai_support.deployment_control.registry import _bounds, _owner
from ai_support.local_operators.custody import LocalCustody
from ai_support.local_operators.inputs import (
    PROFILE_BYTES,
    LocalOperatorError,
    protected_read,
    require,
)
from ai_support.local_operators.installation import insert_journal_pin, lock_platform, read_platform
from ai_support.local_operators.journal import (
    InstallationLocator,
    JournalBinding,
    JournalReader,
    JournalStorage,
    ObjectVersion,
    _storage_from_material,
    digest,
    pin_name,
    validate_head,
    validate_pin,
)
from ai_support.local_operators.journal_storage import deadline
from ai_support.local_operators.journal_transactions import JournalTransactions
from ai_support.local_operators.migration_journal import LocalJournalAttachment, LocalJournalFreeze
from ai_support.local_operators.runtime_journal import LocalJournalObserver, LocalJournalPublisher
from ai_support.s3_io import _remaining


class _ComponentMigrationBase(JournalReader):
    """Raw component transport only; never production original admission."""

    def __init__(
        self,
        scope,
        raw_profile,
        raw_binding,
        installation_file,
        custody,
        *,
        migration_binding,
        migration_url,
    ):
        require(type(custody) is LocalCustody)
        self.scope = scope
        self.binding = JournalBinding.from_profile(raw_profile, scope, raw_binding)
        self.custody = custody
        self.locator = InstallationLocator.from_file(
            installation_file, scope, self.binding, custody
        )
        self.db_binding = validate_binding(migration_binding)
        require(self.db_binding["database_name"] == "application_db")
        validate_connection(self.db_binding, migration_url, "migration")
        self.migration_url = migration_url
        self._unsettled: list[JournalStorage] = []

    def close(self):
        self._unsettled[:] = [owner for owner in self._unsettled if not owner.close()]
        return not self._unsettled

    @contextmanager
    def _transaction(self, end):
        _remaining(end)
        context = psycopg.connect(self.migration_url, autocommit=True, connect_timeout=5)
        try:
            with context as connection, connection.transaction():
                original = connection.row_factory
                try:
                    _bounds(connection)
                    _owner(connection, self.db_binding)
                    connection.row_factory = dict_row
                    lock_platform(connection, self.scope.key())
                    anchor = read_platform(connection, self.scope.key(), generation_only=True)
                    require(
                        anchor is not None
                        and anchor["recovery_generation"] == self.scope.recovery_generation
                    )
                    yield connection
                    _remaining(end)
                finally:
                    connection.row_factory = original
        except psycopg.Error:
            raise LocalOperatorError("Journal transaction rejected") from None

    def _pin_record(self, pin):
        return {"pin": pin, "installation": self.locator.values()}

    def _db_pin(self, connection, expected=None):
        return self._algorithms().pin(connection, expected)

    @asynccontextmanager
    async def _storage(self, expires, end):
        require(not self._unsettled)
        _remaining(end)
        values, locator = self.binding.values(), self.locator.values()
        async with self.custody.observe(
            pin_name(self.scope),
            "initialization.json",
            expected_uid=locator["pin_uid"],
            create=None,
        ) as material:
            pin_raw = material.reveal()
            require(digest(pin_raw) == locator["pin_sha256"])
            pin = validate_pin(pin_raw, self.scope, self.binding)
        _remaining(end)
        ref = values["credential_secret_ref"]
        async with self.custody.observe(
            ref["secret_name"],
            ref["key"],
            expected_uid=values["credential_secret_uid"],
            create=None,
        ) as material:
            ca = protected_read(Path(values["ca_file"]), PROFILE_BYTES)
            storage = _storage_from_material(self.binding, material, ca)
            try:
                self._verified(storage.versioning(expires))
                genesis_version = ObjectVersion.parse(
                    locator["genesis_head"], self.binding.head_key(self.scope)
                )
                genesis_raw, _ = self._exact(storage, genesis_version, expires)
                genesis = validate_head(genesis_raw, self.scope, self.binding, pin)
                require(
                    genesis["sequence"] == 0
                    and genesis["revision"] == 1
                    and genesis["phase"] == "publishing"
                )
                _remaining(end)
                yield storage, pin
            finally:
                self._unsettled.append(storage)
                if storage.close():
                    self._unsettled.remove(storage)

    def _algorithms(self):
        return JournalTransactions(self.scope, self.binding, self.locator)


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


class ComponentMigrationJournal(_ComponentJournalIO, _ComponentMigrationBase):
    """Migration fixture sharing action algorithms, never original admission."""

    async def call(self, action, **data):
        if not getattr(self, "_migration", False):
            return await super().call(action, **data)
        with self._transaction(self.end) as connection:
            owner = self._algorithms()
            pin = self._pin_record(self.pin)
            if action == "attach":
                insert_journal_pin(
                    connection,
                    self.scope.key(),
                    self.scope.recovery_generation,
                    pin,
                    component=True,
                )
                owner.pin(connection, pin)
                return {"pin_record": pin}
            owner.pin(connection, pin)
            if action == "pin":
                return {"pin_record": pin}
            request = data["request"]
            operation_id = owner.freeze_request(request, self.pin)
            if action == "reserve":
                require(owner.claim(connection, operation_id, "freeze", request))
                self._reserved = {"operation_id": operation_id, "request": request}
                return self._reserved
            require(action == "settle" and data["operation_id"] == operation_id)
            owner.freeze_receipt(operation_id, request, data["receipt"], self.pin)
            return owner.settle(connection, operation_id, data["receipt"], request=request)

    async def freeze_head(self):
        request = self._reserved["request"]
        return await self.put(
            self.binding.head_key(self.scope),
            canonical_json(request["head"]),
            etag=request["predecessor"]["etag"],
        )

    async def _migration_action(self, facade, action, expires, *arguments):
        self.expires, self.end = expires, deadline(expires)
        self._migration = True
        try:
            async with self._storage(expires, self.end) as (self.storage, self.pin):
                service = facade.__new__(facade)
                service._owner = self
                return await getattr(service, action)(*arguments)
        finally:
            self._migration = False

    async def attach_journal(self, expires):
        return await self._migration_action(LocalJournalAttachment, "attach_journal", expires)

    async def freeze_published(self, expected_head, freeze_id, expires):
        return await self._migration_action(
            LocalJournalFreeze, "freeze_published", expires, expected_head.record(), freeze_id
        )


class ComponentJournal(_ComponentJournalIO, _ComponentMigrationBase):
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
