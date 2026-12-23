"""Component-only fixture adapter, never original-installation acceptance.

These tests precreate platform anchors and exercise the canonical transaction
algorithms and orchestration. The production admission constructor is deliberately
not invoked; native original tests must use original_local_operators instead.
"""

import asyncio
from contextlib import contextmanager
from dataclasses import dataclass
from time import monotonic
from types import SimpleNamespace

import psycopg
from psycopg.rows import dict_row

from ai_support.db.binding import validate_binding, validate_connection
from ai_support.deployment_control.registry import _bounds, _owner
from ai_support.local_operators.common import ArgonPool, PlatformPrimitives
from ai_support.local_operators.inputs import (
    LocalOperatorError,
    RuntimeScope,
    _profile_scope,
    require,
)
from ai_support.local_operators.installation import lock_platform, read_platform
from ai_support.local_operators.service import LocalOperators
from ai_support.local_operators.transactions import OperatorTransactions


@dataclass(frozen=True, slots=True)
class ComponentEnrollment:
    scope: RuntimeScope
    bootstrap_name: str
    bootstrap_key: str
    bootstrap_consumer: str

    @classmethod
    def from_profile(cls, raw, deployment, environment, recovery):
        scope, profile = _profile_scope(raw, deployment, environment, recovery)
        ref = profile["spec"]["human_access"]["bootstrap_secret_ref"]
        require(type(ref) is dict)
        return cls(scope, ref["secret_name"], ref["key"], ref["consumer_id"])


class ComponentOperators(PlatformPrimitives):
    def __init__(self, enrollment, binding, database_url, custody, key):
        self.scope, self.custody = enrollment.scope, custody
        self.binding = validate_binding(binding)
        validate_connection(self.binding, database_url, "migration")
        self._url, self._key = database_url, key
        self._actor = self.binding["migration_role"]
        self.argon = ArgonPool()
        self.key = SimpleNamespace(bind=self._hash)
        self.profile = {
            "spec": {
                "human_access": {
                    "bootstrap_secret_ref": {
                        "namespace_ref": "control",
                        "secret_name": enrollment.bootstrap_name,
                        "key": enrollment.bootstrap_key,
                    }
                }
            }
        }
        self.algorithms = OperatorTransactions.__new__(OperatorTransactions)
        self.algorithms.scope = self.scope
        self.algorithms.custody_binding = custody.binding()
        self.algorithms._actor = self._actor
        self.service = LocalOperators.__new__(LocalOperators)
        self.service._owner = self
        self.service.scope, self.service.custody = self.scope, custody

    def local(self):
        pass

    def begin_action(self):
        pass

    async def fresh(self):
        pass

    def close(self):
        self.argon.close()

    @contextmanager
    def _transaction(self, *, initialize=False):
        started = monotonic()
        try:
            with psycopg.connect(self._url, connect_timeout=5) as connection:
                _bounds(connection)
                _owner(connection, self.binding)
                connection.row_factory = dict_row
                lock_platform(connection, self.scope.key())
                if initialize:
                    connection.execute(
                        "INSERT INTO aep.local_platforms(deployment_id,environment_id,recovery_generation,head_sha256) VALUES(%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                        (*self.scope.key(), self.scope.recovery_generation, "0" * 64),
                    )
                anchor = read_platform(connection, self.scope.key(), for_update=True)
                require(
                    anchor is not None
                    and anchor["recovery_generation"] == self.scope.recovery_generation
                )
                yield connection, anchor
                require(monotonic() - started < 10)
        except psycopg.Error:
            raise LocalOperatorError("Component transaction rejected") from None

    def initialize(self):
        with self._transaction(initialize=True):
            pass

    async def call(self, action, **data):
        with self._transaction() as (connection, anchor):
            return self.algorithms.execute(connection, anchor, action, data)

    async def factor(self, function, *args):
        return await self.argon.run(function, *args)

    async def prepare(self, *args, **kwargs):
        return await self.service.prepare(*args, **kwargs)

    async def confirm(self, *args, **kwargs):
        return await self.service.confirm(*args, **kwargs)

    async def reconcile(self, *args, **kwargs):
        return await self.service.reconcile(*args, **kwargs)

    def status(self, *args, **kwargs):
        return asyncio.run(self.service.status(*args, **kwargs))

    def abandon(self, *args, **kwargs):
        return asyncio.run(self.service.abandon(*args, **kwargs))

    def disable(self, *args, **kwargs):
        return asyncio.run(self.service.disable(*args, **kwargs))
