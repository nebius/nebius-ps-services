"""Component algorithms/orchestration only, never original-runtime admission proof.

The fixture deliberately composes the service without invoking its production
constructor. Genuine original tests must enter original_local_authentication.
"""

from contextlib import contextmanager
from time import monotonic
from types import SimpleNamespace

import psycopg
from psycopg.rows import dict_row

from ai_support.deployment_control.registry import _bounds
from ai_support.local_operators.authentication import LocalAuthentication
from ai_support.local_operators.common import ArgonPool, PlatformPrimitives
from ai_support.local_operators.inputs import LocalOperatorError, require
from ai_support.local_operators.installation import lock_platform
from ai_support.local_operators.runtime_transaction_io import validate_result
from ai_support.local_operators.runtime_transactions import RuntimeAuthenticationTransactions


class ComponentAuthentication(PlatformPrimitives):
    def __init__(self, scope, pool, custody, protected_key):
        self.scope, self.pool, self.custody = scope, pool, custody
        self.binding, self._key = pool.binding, protected_key
        self._actor = self.binding["runtime_role"]
        self.key = SimpleNamespace(bind=self._hash)
        self.argon = ArgonPool()
        self.algorithms = RuntimeAuthenticationTransactions.__new__(
            RuntimeAuthenticationTransactions
        )
        self.algorithms.scope = scope
        self.algorithms.custody_binding = custody.binding()
        self.algorithms._actor = self._actor
        self.service = LocalAuthentication.__new__(LocalAuthentication)
        self.service._owner = self
        self.service.scope, self.service.custody = scope, custody

    def local(self):
        pass

    def begin_action(self):
        pass

    def close(self):
        self.argon.close()

    @contextmanager
    def _transaction(self):
        started = monotonic()
        try:
            with self.pool.connection(timeout=5) as connection:
                previous = connection.row_factory
                try:
                    connection.row_factory = dict_row
                    with connection.transaction():
                        _bounds(connection)
                        lock_platform(connection, self.scope.key())
                        anchor = self.algorithms._row(connection, "local_platforms", None, None)
                        require(
                            anchor is not None
                            and anchor["recovery_generation"] == self.scope.recovery_generation
                        )
                        yield connection, anchor
                        require(monotonic() - started < 10)
                finally:
                    connection.row_factory = previous
        except psycopg.Error:
            raise LocalOperatorError("Component authentication transaction rejected") from None

    async def call(self, action, **data):
        with self._transaction() as (connection, anchor):
            result = self.algorithms.execute(connection, anchor, action, data)
        return validate_result(action, data, result)

    async def factor(self, function, *args):
        return await self.argon.run(function, *args)

    async def challenge(self, *args, **kwargs):
        return await self.service.challenge(*args, **kwargs)

    async def password(self, *args, **kwargs):
        return await self.service.password(*args, **kwargs)

    async def second_factor(self, *args, **kwargs):
        return await self.service.second_factor(*args, **kwargs)

    async def current_session(self, *args, **kwargs):
        return await self.service.current_session(*args, **kwargs)
